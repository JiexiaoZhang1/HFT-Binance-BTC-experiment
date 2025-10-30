"""
配置解析与校验逻辑。
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass, field
from typing import Any, Dict, List, Literal


Exchange = Literal["binance-spot", "binance-futures-usds"]
OrderSizeMode = Literal["fixed", "percent_of_equity"]
PersistenceMode = Literal["append", "write"]
WebsocketSpeed = Literal["100ms", "250ms", "500ms"]


@dataclass(slots=True)
class SignalThresholds:
    obi_weight: float
    obi_threshold_buy: float
    obi_threshold_sell: float
    microprice_weight: float
    microprice_delta_threshold: float
    vol_weight: float
    vol_norm_threshold: float
    donchian_weight: float
    donchian_window: int
    buy_gate: float
    sell_gate: float


@dataclass(slots=True)
class CapitalConfig:
    base_currency: str
    symbol: str
    initial_capital: float
    order_size_mode: OrderSizeMode
    order_size_value: float
    exchange: Exchange
    websocket_update_speed: WebsocketSpeed
    time_resolution_ms: int
    signal_set: List[str]
    signal_thresholds: SignalThresholds
    persistence_mode: PersistenceMode
    timezone: str
    ntp_required: bool
    ws_combined_streams: bool = False
    partial_depth_levels: int = 10
    max_reconnect_backoff_ms: int = 10_000
    snapshot_resync_interval_sec: int = 5

    @property
    def symbol_upper(self) -> str:
        return self.symbol.upper()

    @property
    def symbol_lower(self) -> str:
        return self.symbol.lower()


def _require(condition: bool, message: str) -> None:
    if not condition:
        raise ValueError(message)


def _load_signal_thresholds(raw: Dict[str, Any]) -> SignalThresholds:
    required_keys = [
        "obi_weight",
        "obi_threshold_buy",
        "obi_threshold_sell",
        "microprice_weight",
        "microprice_delta_threshold",
        "vol_weight",
        "vol_norm_threshold",
        "donchian_weight",
        "donchian_window",
        "buy_gate",
        "sell_gate",
    ]
    missing = [key for key in required_keys if key not in raw]
    _require(not missing, f"Missing signal threshold keys: {missing}")
    return SignalThresholds(
        obi_weight=float(raw["obi_weight"]),
        obi_threshold_buy=float(raw["obi_threshold_buy"]),
        obi_threshold_sell=float(raw["obi_threshold_sell"]),
        microprice_weight=float(raw["microprice_weight"]),
        microprice_delta_threshold=float(raw["microprice_delta_threshold"]),
        vol_weight=float(raw["vol_weight"]),
        vol_norm_threshold=float(raw["vol_norm_threshold"]),
        donchian_weight=float(raw["donchian_weight"]),
        donchian_window=int(raw["donchian_window"]),
        buy_gate=float(raw["buy_gate"]),
        sell_gate=float(raw["sell_gate"]),
    )


def load_config(path: pathlib.Path) -> CapitalConfig:
    """
    从 JSON 文件加载配置并做基础校验。
    """
    with path.open("r", encoding="utf-8") as f:
        raw = json.load(f)

    for key in [
        "base_currency",
        "symbol",
        "initial_capital",
        "order_size_mode",
        "order_size_value",
        "exchange",
        "websocket_update_speed",
        "time_resolution_ms",
        "signal_set",
        "signal_thresholds",
        "persistence_mode",
        "timezone",
        "ntp_required",
    ]:
        _require(key in raw, f"Missing required config key: {key}")

    symbol = str(raw["symbol"])
    _require(symbol.islower(), "symbol 必须小写（Binance WS 要求）。")

    signal_set = list(raw["signal_set"])
    _require(signal_set, "signal_set 不能为空。")

    thresholds = _load_signal_thresholds(dict(raw["signal_thresholds"]))

    return CapitalConfig(
        base_currency=str(raw["base_currency"]),
        symbol=symbol,
        initial_capital=float(raw["initial_capital"]),
        order_size_mode=str(raw["order_size_mode"]),  # type: ignore[arg-type]
        order_size_value=float(raw["order_size_value"]),
        exchange=str(raw["exchange"]),  # type: ignore[arg-type]
        websocket_update_speed=str(raw["websocket_update_speed"]),  # type: ignore[arg-type]
        time_resolution_ms=int(raw["time_resolution_ms"]),
        signal_set=signal_set,
        signal_thresholds=thresholds,
        persistence_mode=str(raw["persistence_mode"]),  # type: ignore[arg-type]
        timezone=str(raw["timezone"]),
        ntp_required=bool(raw["ntp_required"]),
        ws_combined_streams=bool(raw.get("ws_combined_streams", False)),
        partial_depth_levels=int(raw.get("partial_depth_levels", 10)),
        max_reconnect_backoff_ms=int(raw.get("max_reconnect_backoff_ms", 10_000)),
        snapshot_resync_interval_sec=int(raw.get("snapshot_resync_interval_sec", 5)),
    )


def load_default_config() -> CapitalConfig:
    """
    读取默认配置文件。
    """
    project_root = pathlib.Path(__file__).resolve().parent.parent
    path = project_root / "config" / "capital.config.json"
    return load_config(path)

