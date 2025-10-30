"""
时间相关工具。
"""

from __future__ import annotations

import datetime as _dt


def utc_now() -> _dt.datetime:
    """返回当前 UTC 时间，带 tzinfo。"""
    return _dt.datetime.now(tz=_dt.timezone.utc)


def utc_timestamp_ms() -> int:
    """返回当前 UTC 时间戳（毫秒）。"""
    now = utc_now()
    return int(now.timestamp() * 1000)


def format_iso(dt: _dt.datetime | None = None) -> str:
    """ISO8601 格式化，毫秒精度。"""
    dt = dt or utc_now()
    return dt.isoformat(timespec="milliseconds").replace("+00:00", "Z")

