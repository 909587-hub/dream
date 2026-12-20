"""模型调用用量：provider 层上报，worker 在任务收尾时统一写入 usage 表。"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Usage


@dataclass(frozen=True)
class UsageRecord:
    role: str
    provider: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


_collector: ContextVar[list[UsageRecord] | None] = ContextVar("usage_collector", default=None)


@contextmanager
def collect_usage() -> Iterator[list[UsageRecord]]:
    """在任务执行期间收集 provider 上报的用量。

    子任务（gather / TaskGroup）会复制 ContextVar，但拿到的是同一个列表对象，所以都能记进来。
    """
    records: list[UsageRecord] = []
    token = _collector.set(records)
    try:
        yield records
    finally:
        _collector.reset(token)


def record(
    role: str,
    provider: str,
    model: str,
    *,
    input_tokens: int = 0,
    output_tokens: int = 0,
) -> None:
    """provider 每次成功调用后上报一次；不在收集上下文里（例如单测直接调 provider）时静默忽略。"""
    records = _collector.get()
    if records is None:
        return
    records.append(
        UsageRecord(
            role=role,
            provider=provider,
            model=model,
            input_tokens=max(int(input_tokens or 0), 0),
            output_tokens=max(int(output_tokens or 0), 0),
        )
    )


def parse_usage(raw: Any) -> tuple[int, int]:
    """兼容三种协议的 usage 字段。

    - OpenAI chat：prompt_tokens / completion_tokens
    - OpenAI responses 与 Anthropic：input_tokens / output_tokens
    """
    if not isinstance(raw, dict):
        return 0, 0

    def pick(*keys: str) -> int:
        for key in keys:
            value = raw.get(key)
            if isinstance(value, int | float) and not isinstance(value, bool):
                return int(value)
        return 0

    return pick("prompt_tokens", "input_tokens"), pick("completion_tokens", "output_tokens")


async def save_usage(
    session: AsyncSession,
    *,
    project_id: str | None,
    job_id: str | None,
    records: list[UsageRecord],
) -> None:
    if not records:
        return
    session.add_all(
        [
            Usage(
                project_id=project_id,
                job_id=job_id,
                role=r.role,
                provider=r.provider,
                model=r.model,
                input_tokens=r.input_tokens,
                output_tokens=r.output_tokens,
                cost_usd=0.0,
            )
            for r in records
        ]
    )
    await session.commit()


async def project_usage(session: AsyncSession, project_id: str) -> dict[str, Any]:
    """按角色汇总某个项目的模型调用次数与 token。"""
    stmt = select(Usage).where(Usage.project_id == project_id).order_by(Usage.id)
    rows = (await session.execute(stmt)).scalars().all()
    by_role: dict[tuple[str, str, str], dict[str, Any]] = {}
    for row in rows:
        key = (row.role, row.provider, row.model)
        item = by_role.setdefault(
            key,
            {
                "role": row.role,
                "provider": row.provider,
                "model": row.model,
                "calls": 0,
                "inputTokens": 0,
                "outputTokens": 0,
            },
        )
        item["calls"] += 1
        item["inputTokens"] += row.input_tokens
        item["outputTokens"] += row.output_tokens
    items = list(by_role.values())
    return {
        "calls": sum(i["calls"] for i in items),
        "inputTokens": sum(i["inputTokens"] for i in items),
        "outputTokens": sum(i["outputTokens"] for i in items),
        "costUsd": round(sum((r.cost_usd or 0.0) for r in rows), 6),
        "byRole": items,
    }
