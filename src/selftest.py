"""
简单自检脚本：验证交易引擎的资金平衡。
"""

from __future__ import annotations

from .config import load_default_config
from .order_book import LocalOrderBook, OrderBookSnapshot
from .trading import TradeEngine


def run_self_test() -> None:
    config = load_default_config()
    order_book = LocalOrderBook()
    snapshot = OrderBookSnapshot(
        last_update_id=1,
        bids=[(100.0, 1.0), (99.5, 1.0)],
        asks=[(100.5, 1.0), (101.0, 1.0)],
    )
    order_book.initialize_from_snapshot(snapshot)

    engine = TradeEngine(config, order_book)

    trade = engine.maybe_execute("BUY", "selftest", 3.0)
    assert trade is not None, "无法执行自检买单"

    order_book.apply_diff(
        first_update_id=2,
        final_update_id=2,
        bids=[(100.2, 1.0)],
        asks=[(100.8, 1.0)],
        event_time=0,
    )
    engine.update_mark_price()

    trade_sell = engine.maybe_execute("SELL", "selftest", -3.0)
    assert trade_sell is not None, "无法执行自检卖单"

    equity = round(engine.account.equity, 8)
    cash_plus_position = round(engine.account.cash + engine.account.position * engine.account.last_price, 8)
    assert equity == cash_plus_position, "权益与现金+持仓不匹配"

    print("Self-test passed: accounting identity holds.")


if __name__ == "__main__":
    run_self_test()

