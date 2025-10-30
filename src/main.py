"""
系统入口：协调 Binance 行情、信号、交易与看板写入。
"""

from __future__ import annotations

import asyncio
import pathlib

from .binance_ws import BinanceFeed
from .boards import format_signal_board
from .config import load_default_config
from .logging_utils import configure_logging, get_logger
from .monitoring import ErrorRecorder, HeartbeatMonitor
from .order_book import LocalOrderBook
from .persistence import PersistenceManager
from .signals import SignalEngine
from .time_utils import format_iso
from .trading import TradeEngine


logger = get_logger("main")


async def run_system() -> None:
    configure_logging()
    config = load_default_config()

    project_root = pathlib.Path(__file__).resolve().parent.parent
    run_dir = project_root / "run"

    order_book = LocalOrderBook()
    signal_engine = SignalEngine(config, order_book)
    trade_engine = TradeEngine(config, order_book)

    persistence = PersistenceManager(run_dir, config.persistence_mode)
    persistence.set_mode_override("balance_board.txt", "w")
    persistence.set_mode_override("position_board.txt", "w")
    persistence.set_mode_override("signal_board.txt", "w")
    persistence.set_mode_override("heartbeat.txt", "w")
    persistence.set_mode_override("errors.txt", "a")
    await persistence.start()

    heartbeat = HeartbeatMonitor(persistence)
    errors = ErrorRecorder(persistence)

    # 初始化看板
    initial_boards = trade_engine.snapshot_boards(signal_name="INIT")
    for filename, line in initial_boards.items():
        await persistence.write(filename, line)
    await persistence.write("signal_board.txt", f"{format_iso()}  system=INIT  decision=FLAT\n")

    async with BinanceFeed(config, order_book) as feed:
        feed_task = asyncio.create_task(feed.run(), name="binance-feed")
        processor_task = asyncio.create_task(
            _process_events(feed, signal_engine, trade_engine, persistence, heartbeat, errors),
            name="event-processor",
        )
        done, pending = await asyncio.wait(
            {feed_task, processor_task},
            return_when=asyncio.FIRST_EXCEPTION,
        )

        for task in pending:
            task.cancel()
        for task in done:
            if task.exception():
                raise task.exception()

    await persistence.stop()


async def _process_events(
    feed: BinanceFeed,
    signal_engine: SignalEngine,
    trade_engine: TradeEngine,
    persistence: PersistenceManager,
    heartbeat: HeartbeatMonitor,
    errors: ErrorRecorder,
) -> None:
    queue = feed.events
    while True:
        event = await queue.get()
        etype = event.get("type")

        if etype == "depth":
            output = signal_engine.on_depth(event.get("event_time", 0), event.get("transaction_time"))
            if output:
                await persistence.write("signal_board.txt", format_signal_board(output))
                trade_record = trade_engine.maybe_execute(
                    decision=output.decision,
                    signal_name=output.primary_signal,
                    signal_score=output.composite_score,
                )
                boards = trade_engine.snapshot_boards(signal_name=output.primary_signal)
                for filename, line in boards.items():
                    await persistence.write(filename, line)
                if trade_record:
                    await persistence.write("trade_log.txt", trade_record.to_line())
            await heartbeat.incr(events=1)
        elif etype == "trade":
            signal_engine.on_trade(event["price"], event["quantity"], event["event_time"])
        elif etype == "error":
            await errors.record(event["message"])
            await heartbeat.incr(drops=1)
        else:
            logger.debug("未识别事件类型: %s", etype)


def main() -> None:
    try:
        asyncio.run(run_system())
    except KeyboardInterrupt:
        logger.info("系统已停止（Ctrl+C）")


if __name__ == "__main__":
    main()
