"""任务执行上下文：handler 通过它上报进度，并访问任务参数与数据库会话工厂。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

EmitFn = Callable[[str, dict[str, Any]], Awaitable[None]]


class JobContext:
    def __init__(
        self,
        *,
        job_id: str,
        project_id: str,
        step: str,
        params: dict[str, Any],
        session_factory: async_sessionmaker[AsyncSession],
        emit_fn: EmitFn,
    ) -> None:
        self.job_id = job_id
        self.project_id = project_id
        self.step = step
        self.params = params
        self.session_factory = session_factory
        self._emit_fn = emit_fn

    async def emit(self, payload: dict[str, Any], event: str = "progress") -> None:
        """记录一条事件（落库 + 通知 SSE 订阅者）。event 一般是 progress。"""
        await self._emit_fn(event, payload)
