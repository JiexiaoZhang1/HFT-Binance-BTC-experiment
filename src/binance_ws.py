"""
Binance WebSocket / REST 客户端，用于驱动本地订单簿与成交事件。
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from dataclasses import dataclass
from typing import Any, AsyncIterator, Dict, Iterable, List, Optional

import aiohttp
from aiohttp import ClientSession

from .config import CapitalConfig
from .logging_utils import get_logger
from .order_book import LocalOrderBook, OrderBookSnapshot, PriceLevel
from .time_utils import format_iso


logger = get_logger("binance_ws")


@dataclass(slots=True)
class DepthUpdateEvent:
    event_time: int
    transaction_time: int | None
    best_bid: PriceLevel | None
    best_ask: PriceLevel | None


@dataclass(slots=True)
class TradeEvent:
    event_time: int
    trade_time: int
    price: float
    quantity: float
    is_buyer_maker: bool


class BinanceFeed:
    """
    Binance 行情聚合：维持订单簿并产出深度/成交事件。
    """

    def __init__(self, config: CapitalConfig, order_book: LocalOrderBook) -> None:
        self.config = config
        self.order_book = order_book
        self._session: ClientSession | None = None
        self._stopped = asyncio.Event()
        self._event_queue: "asyncio.Queue[Dict[str, Any]]" = asyncio.Queue(maxsize=10_000)

    @property
    def events(self) -> "asyncio.Queue[Dict[str, Any]]":
        return self._event_queue

    async def __aenter__(self) -> "BinanceFeed":
        self._session = aiohttp.ClientSession()
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        await self.stop()

    async def stop(self) -> None:
        self._stopped.set()
        if self._session and not self._session.closed:
            await self._session.close()
        self._session = None

    async def run(self) -> None:
        """
        持续运行，自动重连。调用该方法前需进入 async context。
        """
        assert self._session is not None, "ClientSession 未初始化，需使用 async context。"
        backoff = 1.0
        max_backoff = self.config.max_reconnect_backoff_ms / 1000.0
        while not self._stopped.is_set():
            try:
                await self._connect_and_stream(self._session)
                backoff = 1.0
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.exception("Binance feed 异常，准备重连：%s", exc)
                await self._push_error(f"feed_error: {exc!r}")
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, max_backoff)

    async def _connect_and_stream(self, session: ClientSession) -> None:
        stream_url = self._build_stream_url()
        logger.info("连接 Binance WebSocket: %s", stream_url)

        buffered_depth_events: List[Dict[str, Any]] = []

        async with session.ws_connect(stream_url, heartbeat=30) as ws:
            snapshot_task = asyncio.create_task(self._fetch_snapshot(session))
            snapshot_ready = False
            while not self._stopped.is_set():
                msg = await ws.receive()

                if msg.type == aiohttp.WSMsgType.TEXT:
                    payload = json.loads(msg.data)
                    stream = payload.get("stream")
                    data = payload.get("data") or payload
                    event_type = data.get("e")

                    if event_type == "depthUpdate":
                        if not snapshot_ready:
                            if snapshot_task.done():
                                snapshot_task.result()  # 触发异常（若有）
                                snapshot_ready = True
                            else:
                                buffered_depth_events.append(data)
                                continue
                        if not snapshot_ready:
                            buffered_depth_events.append(data)
                            continue
                        await self._handle_depth(data, buffered_depth_events)
                    elif event_type in {"trade", "aggTrade"}:
                        await self._handle_trade(data)
                    else:
                        logger.debug("忽略事件: %s", event_type)
                elif msg.type == aiohttp.WSMsgType.ERROR:
                    raise RuntimeError(f"WebSocket 错误: {ws.exception()}")
                elif msg.type == aiohttp.WSMsgType.CLOSED:
                    logger.warning("WebSocket 已关闭")
                    break
                else:
                    continue
            if not snapshot_task.done():
                snapshot_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await snapshot_task

    def _build_stream_url(self) -> str:
        base = "wss://stream.binance.com:9443"
        if self.config.exchange == "binance-futures-usds":
            base = "wss://fstream.binance.com"

        streams = [
            f"{self.config.symbol_lower}@depth@{self.config.websocket_update_speed}",
            f"{self.config.symbol_lower}@trade",
        ]
        stream_path = "/stream?streams=" + "/".join(streams)
        return f"{base}{stream_path}"

    async def _fetch_snapshot(self, session: ClientSession) -> OrderBookSnapshot:
        rest_base = "https://api.binance.com"
        if self.config.exchange == "binance-futures-usds":
            rest_base = "https://fapi.binance.com"

        depth_limit = 1000
        url = f"{rest_base}/api/v3/depth"
        if self.config.exchange == "binance-futures-usds":
            url = f"{rest_base}/fapi/v1/depth"

        params = {"symbol": self.config.symbol_upper, "limit": depth_limit}
        async with session.get(url, params=params, timeout=5) as resp:
            resp.raise_for_status()
            data = await resp.json()

        bids = [(float(price), float(qty)) for price, qty in data["bids"]]
        asks = [(float(price), float(qty)) for price, qty in data["asks"]]
        snapshot = OrderBookSnapshot(
            last_update_id=int(data["lastUpdateId"]),
            bids=bids,
            asks=asks,
        )
        self.order_book.initialize_from_snapshot(snapshot)
        logger.info(
            "订单簿快照加载完成 lastUpdateId=%s depth=%s/%s",
            snapshot.last_update_id,
            len(bids),
            len(asks),
        )
        return snapshot

    async def _handle_depth(
        self,
        data: Dict[str, Any],
        buffered: List[Dict[str, Any]],
    ) -> None:
        if self.order_book.last_update_id is None:
            logger.debug("订单簿尚未初始化，缓冲 diff。")
            buffered.append(data)
            return

        first_update = int(data["U"])
        final_update = int(data["u"])

        if buffered:
            # 首次应用：滤掉旧 diff。
            last_id = self.order_book.last_update_id or 0
            for event in buffered:
                f_u = int(event["u"])
                if f_u <= last_id:
                    continue
                await self._apply_depth_event(event)
            buffered.clear()

        await self._apply_depth_event(data)

    async def _apply_depth_event(self, data: Dict[str, Any]) -> None:
        first_update = int(data["U"])
        final_update = int(data["u"])
        event_time = int(data.get("E", 0))
        transaction_time = int(data.get("T", 0)) if data.get("T") else None
        bids = [(float(price), float(qty)) for price, qty in data["b"]]
        asks = [(float(price), float(qty)) for price, qty in data["a"]]

        try:
            applied = self.order_book.apply_diff(
                first_update_id=first_update,
                final_update_id=final_update,
                bids=bids,
                asks=asks,
                event_time=event_time,
            )
        except RuntimeError as exc:
            await self._push_error(f"order_book_desync: {exc}")
            raise

        if applied:
            best_bid = self.order_book.best_bid()
            best_ask = self.order_book.best_ask()
            update = {
                "type": "depth",
                "event_time": event_time,
                "transaction_time": transaction_time,
                "best_bid": best_bid,
                "best_ask": best_ask,
                "mid_price": self.order_book.mid_price(),
            }
            await self._event_queue.put(update)

    async def _handle_trade(self, data: Dict[str, Any]) -> None:
        event = {
            "type": "trade",
            "event_time": int(data["E"]),
            "trade_time": int(data.get("T") or data["E"]),
            "price": float(data["p"]),
            "quantity": float(data["q"]),
            "is_buyer_maker": bool(data["m"]),
        }
        await self._event_queue.put(event)

    async def _push_error(self, message: str) -> None:
        await self._event_queue.put(
            {
                "type": "error",
                "ts": format_iso(),
                "message": message,
            }
        )
