"""步骤产物读写：当前版本 = 该步最大 version；重做某步会清掉下游失效产物。"""

from __future__ import annotations

from typing import Any

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Artifact, Project, utcnow

STEPS: list[str] = ["research", "outline", "content", "illustrate", "layout", "cover"]

# 正文评审不是流水线的一步，但同样作为产物落库（job step = "review"）
REVIEW_STEP = "review"
RUNNABLE_STEPS: frozenset[str] = frozenset([*STEPS, REVIEW_STEP])

# 重做这些步骤会让下游产物失效；layout / cover 是"呈现"步骤，重排不丢封面，重出封面会重排
INVALIDATING_STEPS: frozenset[str] = frozenset({"research", "outline", "content", "illustrate"})

# 正文或其上游变了，基于旧正文的评审也失效
_REVIEW_RESET_STEPS: frozenset[str] = frozenset({"research", "outline", "content"})

# 与旧版项目 JSON 字段的映射，用于兼容前端读取
STEP_FIELDS: dict[str, str] = {
    "research": "research",
    "outline": "outline",
    "content": "article",
    "illustrate": "illustrations",
    "layout": "layout",
    "cover": "cover",
}


async def current_artifacts(session: AsyncSession, project_id: str) -> dict[str, Any]:
    rows = (
        await session.execute(
            select(Artifact)
            .where(Artifact.project_id == project_id)
            .order_by(Artifact.step, Artifact.version)
        )
    ).scalars()
    out: dict[str, Any] = {}
    for art in rows:
        out[art.step] = art.data
    return out


async def current_fields(session: AsyncSession, project_id: str) -> dict[str, Any]:
    """当前产物，按旧版项目字段名（article / illustrations …）索引。"""
    arts = await current_artifacts(session, project_id)
    return {STEP_FIELDS[step]: data for step, data in arts.items() if step in STEP_FIELDS}


async def save_artifact(
    session: AsyncSession,
    project_id: str,
    step: str,
    data: Any,
    *,
    invalidate_downstream: bool = True,
) -> Artifact:
    if step not in RUNNABLE_STEPS:
        raise ValueError(f"未知步骤 {step}")

    max_version = (
        await session.execute(
            select(func.max(Artifact.version)).where(
                Artifact.project_id == project_id, Artifact.step == step
            )
        )
    ).scalar()
    artifact = Artifact(
        project_id=project_id,
        step=step,
        version=int(max_version or 0) + 1,
        data=data,
    )
    session.add(artifact)

    if invalidate_downstream and step in STEPS:
        downstream = STEPS[STEPS.index(step) + 1 :]
        if downstream:
            await session.execute(
                delete(Artifact).where(
                    Artifact.project_id == project_id, Artifact.step.in_(downstream)
                )
            )
    if step in _REVIEW_RESET_STEPS:
        await session.execute(
            delete(Artifact).where(Artifact.project_id == project_id, Artifact.step == REVIEW_STEP)
        )

    project = await session.get(Project, project_id)
    if project is not None:
        project.updated_at = utcnow()

    await session.flush()
    return artifact


async def invalidate_after(session: AsyncSession, project_id: str, step: str) -> None:
    """清掉某步之后的所有下游产物（例如前端手动保存大纲后）。"""
    if step not in STEPS:
        return
    downstream = STEPS[STEPS.index(step) + 1 :]
    if downstream:
        await session.execute(
            delete(Artifact).where(Artifact.project_id == project_id, Artifact.step.in_(downstream))
        )
    if step in _REVIEW_RESET_STEPS:
        await session.execute(
            delete(Artifact).where(Artifact.project_id == project_id, Artifact.step == REVIEW_STEP)
        )


async def delete_artifacts(session: AsyncSession, project_id: str, steps: list[str]) -> None:
    """按步骤名精确删除产物（例如换图后只清排版，不动封面）。"""
    if not steps:
        return
    await session.execute(
        delete(Artifact).where(Artifact.project_id == project_id, Artifact.step.in_(steps))
    )
