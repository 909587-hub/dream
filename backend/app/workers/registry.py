"""步骤 handler 注册表。阶段 2 会在这里注册六步流水线。"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from app.workers.context import JobContext

StepHandler = Callable[["JobContext"], Awaitable[Any]]

_HANDLERS: dict[str, StepHandler] = {}


def register_handler(step: str, handler: StepHandler) -> None:
    _HANDLERS[step] = handler


def unregister_handler(step: str) -> None:
    _HANDLERS.pop(step, None)


def get_handler(step: str) -> StepHandler | None:
    return _HANDLERS.get(step)


def registered_steps() -> set[str]:
    return set(_HANDLERS)
