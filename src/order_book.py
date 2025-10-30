"""
本地订单簿维护逻辑。
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, Iterable, List, Tuple

from .time_utils import format_iso, utc_now


PriceLevel = Tuple[float, float]


@dataclass(slots=True)
class OrderBookSnapshot:
    last_update_id: int
    bids: List[PriceLevel]
    asks: List[PriceLevel]
    fetched_at: str = field(default_factory=lambda: format_iso())


class LocalOrderBook:
    """
    Binance 官方本地订单簿维护流程的轻量实现。
    """

    def __init__(self) -> None:
        self._bids: Dict[float, float] = {}
        self._asks: Dict[float, float] = {}
        self._last_update_id: int | None = None
        self._last_event_time: int | None = None

    @property
    def last_update_id(self) -> int | None:
        return self._last_update_id

    @property
    def last_event_time(self) -> int | None:
        return self._last_event_time

    def initialize_from_snapshot(self, snapshot: OrderBookSnapshot) -> None:
        self._bids = {price: qty for price, qty in snapshot.bids if qty > 0}
        self._asks = {price: qty for price, qty in snapshot.asks if qty > 0}
        self._last_update_id = snapshot.last_update_id

    def apply_diff(
        self,
        first_update_id: int,
        final_update_id: int,
        bids: Iterable[PriceLevel],
        asks: Iterable[PriceLevel],
        event_time: int,
    ) -> bool:
        """
        应用增量更新。返回更新是否成功。
        """
        if self._last_update_id is None:
            return False

        if final_update_id <= self._last_update_id:
            return False

        if first_update_id > self._last_update_id + 1:
            raise RuntimeError(
                "Diff gap detected, need to resync snapshot "
                f"(first={first_update_id}, last={self._last_update_id})"
            )

        for price, qty in bids:
            if qty == 0.0:
                self._bids.pop(price, None)
            else:
                self._bids[price] = qty

        for price, qty in asks:
            if qty == 0.0:
                self._asks.pop(price, None)
            else:
                self._asks[price] = qty

        self._last_update_id = final_update_id
        self._last_event_time = event_time
        return True

    def best_bid(self) -> PriceLevel | None:
        if not self._bids:
            return None
        price = max(self._bids.keys())
        return price, self._bids[price]

    def best_ask(self) -> PriceLevel | None:
        if not self._asks:
            return None
        price = min(self._asks.keys())
        return price, self._asks[price]

    def mid_price(self) -> float | None:
        bid = self.best_bid()
        ask = self.best_ask()
        if not bid or not ask:
            return None
        return (bid[0] + ask[0]) / 2.0

    def top_levels(self, side: str, levels: int) -> List[PriceLevel]:
        """
        返回 bids/asks 前 N 档（price, qty）列表。
        """
        book = self._bids if side == "bid" else self._asks
        reverse = side == "bid"
        sorted_levels = sorted(book.items(), key=lambda kv: kv[0], reverse=reverse)
        return sorted_levels[:levels]

    def aggregate_volume(self, side: str, depth: int) -> float:
        return sum(qty for _, qty in self.top_levels(side, depth))

    def to_dict(self, depth: int = 5) -> Dict[str, List[PriceLevel]]:
        return {
            "bids": self.top_levels("bid", depth),
            "asks": self.top_levels("ask", depth),
            "last_update_id": self._last_update_id or 0,
            "last_event_time": self._last_event_time,
            "snapshot_at": format_iso() if self._last_update_id else None,
        }

