"""Skill 清单与提交预览接口：不调用模型，只返回将提交给模型的输入、提示词和输出契约。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import NotFoundError
from app.models import Project
from app.services import artifacts as artifact_service
from app.services import skill_runs as skill_run_service
from app.skills import registry

router = APIRouter(tags=["skills"])


class SkillPreviewRequest(BaseModel):
    params: dict[str, Any] = Field(default_factory=dict)


@router.get("/skills")
async def list_skills() -> dict[str, Any]:
    return {"skills": registry.list_skills()}


@router.get("/projects/{project_id}/skill-runs")
async def list_skill_runs(
    project_id: str,
    skill: str | None = None,
    limit: int = 5,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """最近几次实际提交的 Skill 快照（新→旧），可按步骤过滤。"""
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    if skill is not None and registry.get_manifest(skill) is None:
        raise NotFoundError(f"未知 Skill {skill}")
    runs = await skill_run_service.list_runs(
        session, project_id, skill=skill, limit=max(1, min(limit, 20))
    )
    return {"runs": [skill_run_service.serialize_run(run) for run in runs]}


@router.post("/projects/{project_id}/skills/{skill}/preview")
async def preview_skill(
    project_id: str,
    skill: str,
    body: SkillPreviewRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    if registry.get_manifest(skill) is None:
        raise NotFoundError(f"未知 Skill {skill}")
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    arts = await artifact_service.current_fields(session, project_id)
    params = (body.params if body else None) or {}
    return registry.build_preview(skill, project, arts, params)
