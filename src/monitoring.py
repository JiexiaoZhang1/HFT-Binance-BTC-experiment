"""
心跳与错误记录工具。
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Dict

from .persistence import PersistenceManager
from .time_utils import format_iso


@dataclass(slots=True)
class HeartbeatState:
    events: int = 0
    drops: int = 0
    reconnects: int = 0
    last_update_iso: str = field(default_factory=format_iso)


class HeartbeatMonitor:
    def __init__(self, persistence: PersistenceManager, filename: str = "heartbeat.txt") -> None:
        self.persistence = persistence
        self.filename = filename
        self.persistence.set_mode_override(filename, "w")
        self._state = HeartbeatState()
        self._lock = asyncio.Lock()

    async def incr(self, *, events: int = 0, drops: int = 0, reconnects: int = 0) -> None:
        async with self._lock:
            self._state.events += events
            self._state.drops += drops
            self._state.reconnects += reconnects
            await self._flush_locked()

    async def flush(self) -> None:
        async with self._lock:
            await self._flush_locked()

    async def _flush_locked(self) -> None:
        self._state.last_update_iso = format_iso()
        line = (
            f"{self._state.last_update_iso}  "
            f"events={self._state.events}  "
            f"drops={self._state.drops}  "
            f"reconnects={self._state.reconnects}\n"
        )
        await self.persistence.write(self.filename, line)


class ErrorRecorder:
    def __init__(self, persistence: PersistenceManager, filename: str = "errors.txt") -> None:
        self.persistence = persistence
        self.filename = filename
        self.persistence.set_mode_override(filename, "a")

    async def record(self, message: str) -> None:
        line = f"{format_iso()}  {message}\n"
        await self.persistence.write(self.filename, line)
