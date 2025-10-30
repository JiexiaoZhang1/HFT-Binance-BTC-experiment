"""
异步文本写入工具，用于维护 run/ 目录下的看板文件。
"""

from __future__ import annotations

import asyncio
import pathlib
from dataclasses import dataclass
from typing import Dict, Optional

from .config import PersistenceMode
from .logging_utils import get_logger


logger = get_logger("persistence")


@dataclass(slots=True)
class WriteRequest:
    path: pathlib.Path
    content: str
    mode: str  # "w" 或 "a"


class AsyncFileWriter:
    def __init__(self) -> None:
        self._queue: "asyncio.Queue[Optional[WriteRequest]]" = asyncio.Queue()
        self._task: asyncio.Task[None] | None = None

    async def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        await self._queue.put(None)
        if self._task:
            await self._task
            self._task = None

    async def write(self, request: WriteRequest) -> None:
        await self._queue.put(request)

    async def _run(self) -> None:
        while True:
            request = await self._queue.get()
            if request is None:
                break
            await asyncio.to_thread(self._write_sync, request)

    @staticmethod
    def _write_sync(request: WriteRequest) -> None:
        request.path.parent.mkdir(parents=True, exist_ok=True)
        with request.path.open(request.mode, encoding="utf-8") as f:
            f.write(request.content)


class PersistenceManager:
    def __init__(self, root: pathlib.Path, default_mode: PersistenceMode) -> None:
        self.root = root
        self.default_mode = default_mode
        self._writer = AsyncFileWriter()
        self._mode_overrides: Dict[str, str] = {}

    async def start(self) -> None:
        await self._writer.start()

    async def stop(self) -> None:
        await self._writer.stop()

    def set_mode_override(self, filename: str, mode: str) -> None:
        """
        指定某文件使用的写入模式，例如 heartbeat 采用覆盖写 (`w`)。
        """
        self._mode_overrides[filename] = mode

    async def write(self, filename: str, content: str) -> None:
        mode = self._mode_overrides.get(filename)
        if not mode:
            mode = "a" if self.default_mode == "append" else "w"
        path = self.root / filename
        request = WriteRequest(path=path, content=content, mode=mode)
        await self._writer.write(request)

