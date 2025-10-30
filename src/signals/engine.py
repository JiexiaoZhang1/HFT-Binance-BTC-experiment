"""
复合信号引擎：OBI、Microprice、Vol Spike、Donchian。
"""

from __future__ import annotations

import collections
from dataclasses import dataclass
from typing import Deque, Dict, Optional

from ..config import CapitalConfig, SignalThresholds
from ..order_book import LocalOrderBook
from ..time_utils import format_iso


@dataclass(slots=True)
class SignalOutput:
    ts_utc: str
    event_time: int
    mid_price: float
    obi: float
    microprice_delta_bps: float
    vol_spike: float
    donchian_break: int
    composite_score: float
    decision: str
    primary_signal: str


class SignalEngine:
    def __init__(self, config: CapitalConfig, order_book: LocalOrderBook) -> None:
        self.config = config
        self.order_book = order_book
        self.thresholds: SignalThresholds = config.signal_thresholds
        self.depth_levels = config.partial_depth_levels
        self.time_resolution_ms = config.time_resolution_ms

        self._last_emit_ms: int | None = None
        self._price_window: Deque[float] = collections.deque(maxlen=self.thresholds.donchian_window)
        self._vol_ema: float | None = None
        self._last_mid: float | None = None
        self._prev_mid: float | None = None

    def on_depth(self, event_time: int, transaction_time: Optional[int]) -> SignalOutput | None:
        best_bid = self.order_book.best_bid()
        best_ask = self.order_book.best_ask()
        if not best_bid or not best_ask:
            return None

        mid = (best_bid[0] + best_ask[0]) / 2.0
        current_ms = event_time or transaction_time or 0

        if self._last_emit_ms is not None:
            delta = current_ms - self._last_emit_ms
            if delta < self.time_resolution_ms:
                # 仅更新窗口，不输出信号。
                self._update_state(mid)
                return None

        self._update_state(mid)
        self._last_emit_ms = current_ms

        obi = self._calc_obi()
        micro_delta = self._calc_microprice_delta(best_bid, best_ask)
        vol = self._calc_vol_spike(mid)
        donchian = self._calc_donchian_break(mid)

        composite, primary = self._compose_score(obi, micro_delta, vol, donchian, mid)
        decision = self._decide(composite)

        return SignalOutput(
            ts_utc=format_iso(),
            event_time=current_ms,
            mid_price=mid,
            obi=obi,
            microprice_delta_bps=micro_delta,
            vol_spike=vol,
            donchian_break=donchian,
            composite_score=composite,
            decision=decision,
            primary_signal=primary,
        )

    def on_trade(self, price: float, quantity: float, event_time: int) -> None:
        # 目前主要基于盘口信号，保留接口用于未来扩展。
        pass

    def _update_state(self, mid_price: float) -> None:
        self._prev_mid = self._last_mid
        self._price_window.append(mid_price)
        self._last_mid = mid_price

    def _calc_obi(self) -> float:
        bids = self.order_book.top_levels("bid", self.depth_levels)
        asks = self.order_book.top_levels("ask", self.depth_levels)
        bid_vol = sum(qty for _, qty in bids)
        ask_vol = sum(qty for _, qty in asks)
        total = bid_vol + ask_vol
        if total == 0:
            return 0.0
        return (bid_vol - ask_vol) / total

    def _calc_microprice_delta(self, best_bid, best_ask) -> float:
        bid_price, bid_qty = best_bid
        ask_price, ask_qty = best_ask
        denom = bid_qty + ask_qty
        if denom == 0:
            return 0.0
        microprice = (ask_price * bid_qty + bid_price * ask_qty) / denom
        mid = (ask_price + bid_price) / 2.0
        if mid == 0:
            return 0.0
        delta_ratio = (microprice - mid) / mid
        return delta_ratio * 10_000  # 转换为基点

    def _calc_vol_spike(self, mid_price: float) -> float:
        if len(self._price_window) < 2:
            return 0.0
        price_range = max(self._price_window) - min(self._price_window)
        if price_range <= 0:
            return 0.0
        alpha = 2 / (self.thresholds.donchian_window + 1)
        if self._vol_ema is None:
            self._vol_ema = price_range
        else:
            self._vol_ema = alpha * price_range + (1 - alpha) * self._vol_ema
        if self._vol_ema == 0:
            return 0.0
        return price_range / self._vol_ema

    def _calc_donchian_break(self, mid_price: float) -> int:
        if len(self._price_window) < self._price_window.maxlen:
            return 0
        high = max(self._price_window)
        low = min(self._price_window)
        epsilon = 1e-6
        if mid_price >= high - epsilon:
            return 1
        if mid_price <= low + epsilon:
            return -1
        return 0

    def _compose_score(
        self,
        obi: float,
        micro_delta: float,
        vol_spike: float,
        donchian: int,
        mid_price: float,
    ) -> tuple[float, str]:
        thresholds = self.thresholds
        components: Dict[str, float] = {}

        obi_threshold = max(abs(thresholds.obi_threshold_buy), abs(thresholds.obi_threshold_sell))
        if abs(obi) >= obi_threshold:
            components["obi"] = obi * thresholds.obi_weight
        else:
            components["obi"] = obi * thresholds.obi_weight * 0.5

        if abs(micro_delta) >= thresholds.microprice_delta_threshold:
            components["microprice"] = micro_delta * thresholds.microprice_weight
        else:
            components["microprice"] = micro_delta * thresholds.microprice_weight * 0.5

        vol_component = 0.0
        if vol_spike > thresholds.vol_norm_threshold:
            if self._prev_mid is not None:
                if mid_price > self._prev_mid:
                    vol_direction = 1
                elif mid_price < self._prev_mid:
                    vol_direction = -1
                else:
                    vol_direction = 0
            else:
                vol_direction = 0
            vol_component = vol_direction * vol_spike * thresholds.vol_weight
        components["vol_spike"] = vol_component

        components["donchian"] = donchian * thresholds.donchian_weight

        composite = sum(components.values())
        primary = max(components.items(), key=lambda kv: abs(kv[1]))[0] if components else "none"
        return composite, primary

    def _decide(self, composite: float) -> str:
        if composite >= self.thresholds.buy_gate:
            return "BUY"
        if composite <= self.thresholds.sell_gate:
            return "SELL"
        return "FLAT"
