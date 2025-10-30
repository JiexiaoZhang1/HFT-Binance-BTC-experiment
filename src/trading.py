"""
交易执行与账户状态管理。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Optional

from .config import CapitalConfig
from .order_book import LocalOrderBook
from .time_utils import format_iso


@dataclass(slots=True)
class AccountState:
    cash: float
    position: float
    avg_entry_price: float
    realized_pnl: float
    last_price: float

    @property
    def equity(self) -> float:
        return self.cash + self.position * self.last_price

    @property
    def unrealized_pnl(self) -> float:
        if self.position == 0 or self.avg_entry_price == 0:
            return 0.0
        return (self.last_price - self.avg_entry_price) * self.position


@dataclass(slots=True)
class TradeRecord:
    ts_utc: str
    side: str
    price: float
    qty: float
    notional: float
    signal_name: str
    signal_score: float
    pre_equity: float
    post_equity: float
    position_before: float
    position_after: float
    comment: str

    def to_line(self) -> str:
        return (
            f"{self.ts_utc}  {self.side}  {self.price:.2f}  {self.qty:.6f}  {self.notional:.2f}  "
            f"{self.signal_name}  {self.signal_score:.2f}  "
            f"{self.pre_equity:.2f}  {self.post_equity:.2f}  "
            f"{self.position_before:.6f}  {self.position_after:.6f}  {self.comment}\n"
        )


@dataclass(slots=True)
class BalanceBoard:
    ts_utc: str
    equity: float
    cash: float
    unrealized_pnl: float
    realized_pnl: float
    last_price: float
    last_signal: str
    last_trade_ts: str

    def to_line(self) -> str:
        return (
            f"{self.ts_utc}  equity={self.equity:.2f}  cash={self.cash:.2f}  "
            f"unrealized_pnl={self.unrealized_pnl:.2f}  realized_pnl={self.realized_pnl:.2f}  "
            f"last_price={self.last_price:.2f}  last_signal={self.last_signal}  "
            f"last_trade_ts={self.last_trade_ts}\n"
        )


@dataclass(slots=True)
class PositionBoard:
    ts_utc: str
    side: str
    qty: float
    avg_entry_price: float
    last_price: float
    mtm_pnl: float

    def to_line(self) -> str:
        return (
            f"{self.ts_utc}  side={self.side}  qty={self.qty:.6f}  "
            f"avg_entry_price={self.avg_entry_price:.2f}  last_price={self.last_price:.2f}  "
            f"mtm_pnl={self.mtm_pnl:.2f}\n"
        )


class TradeEngine:
    def __init__(self, config: CapitalConfig, order_book: LocalOrderBook) -> None:
        self.config = config
        self.order_book = order_book
        self.account = AccountState(
            cash=config.initial_capital,
            position=0.0,
            avg_entry_price=0.0,
            realized_pnl=0.0,
            last_price=0.0,
        )
        self.last_trade_ts = ""

    def _current_price(self) -> float:
        mid = self.order_book.mid_price()
        return mid or 0.0

    def update_mark_price(self) -> None:
        price = self._current_price()
        if price > 0:
            self.account.last_price = price

    def _resolve_order_size(self, price: float) -> float:
        mode = self.config.order_size_mode
        value = self.config.order_size_value
        if mode == "fixed":
            return value
        equity = self.account.equity or self.config.initial_capital
        qty = (equity * value) / price if price > 0 else 0.0
        return max(qty, 0.0)

    def maybe_execute(self, decision: str, signal_name: str, signal_score: float) -> Optional[TradeRecord]:
        if decision not in {"BUY", "SELL"}:
            return None

        best_bid = self.order_book.best_bid()
        best_ask = self.order_book.best_ask()
        if not best_bid or not best_ask:
            return None

        price = best_ask[0] if decision == "BUY" else best_bid[0]
        qty = self._resolve_order_size(price)
        if qty <= 0:
            return None

        signed_qty = qty if decision == "BUY" else -qty
        position_before = self.account.position
        pre_equity = self.account.equity

        self._apply_fill(price, signed_qty)

        self.account.last_price = self._current_price() or price
        post_equity = self.account.equity
        self.last_trade_ts = format_iso()

        record = TradeRecord(
            ts_utc=self.last_trade_ts,
            side=decision,
            price=price,
            qty=qty,
            notional=price * qty,
            signal_name=signal_name,
            signal_score=signal_score,
            pre_equity=pre_equity,
            post_equity=post_equity,
            position_before=position_before,
            position_after=self.account.position,
            comment="ignore_fee_slippage",
        )
        return record

    def _apply_fill(self, price: float, signed_qty: float) -> None:
        # 更新现金：买入减少现金，卖出增加现金
        self.account.cash -= price * signed_qty

        position = self.account.position
        avg_price = self.account.avg_entry_price

        if position > 0 and signed_qty < 0:
            offset_qty = min(position, abs(signed_qty))
            self.account.realized_pnl += (price - avg_price) * offset_qty
        elif position < 0 and signed_qty > 0:
            offset_qty = min(abs(position), signed_qty)
            self.account.realized_pnl += (avg_price - price) * offset_qty

        new_position = position + signed_qty

        if new_position == 0:
            avg_price = 0.0
        elif position == 0:
            avg_price = price
        elif position > 0 and new_position > 0:
            if signed_qty > 0:
                total_qty = position + signed_qty
                avg_price = ((avg_price * position) + (price * signed_qty)) / total_qty if total_qty else price
            else:
                # 减仓后仍为多头，均价保持不变
                avg_price = avg_price
        elif position < 0 and new_position < 0:
            if signed_qty < 0:
                total_qty = abs(position) + abs(signed_qty)
                avg_price = ((avg_price * abs(position)) + (price * abs(signed_qty))) / total_qty if total_qty else price
            else:
                avg_price = avg_price
        else:
            # 方向翻转：新的头寸按当前成交价计
            avg_price = price

        self.account.position = new_position
        self.account.avg_entry_price = avg_price

    def snapshot_boards(self, signal_name: str) -> Dict[str, str]:
        self.update_mark_price()
        ts = format_iso()
        balance = BalanceBoard(
            ts_utc=ts,
            equity=self.account.equity,
            cash=self.account.cash,
            unrealized_pnl=self.account.unrealized_pnl,
            realized_pnl=self.account.realized_pnl,
            last_price=self.account.last_price,
            last_signal=signal_name,
            last_trade_ts=self.last_trade_ts,
        )
        position_side = "LONG" if self.account.position > 0 else "SHORT" if self.account.position < 0 else "FLAT"
        position_board = PositionBoard(
            ts_utc=ts,
            side=position_side,
            qty=abs(self.account.position),
            avg_entry_price=self.account.avg_entry_price,
            last_price=self.account.last_price,
            mtm_pnl=self.account.unrealized_pnl,
        )
        return {
            "balance_board.txt": balance.to_line(),
            "position_board.txt": position_board.to_line(),
        }
