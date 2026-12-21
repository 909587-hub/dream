"""项目接口：CRUD。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.schemas import ProjectCreate, ProjectUpdate
from app.services import projects as project_service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.get("")
async def list_projects(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    return {"projects": await project_service.list_projects(session)}


@router.post("")
async def create_project(
    body: ProjectCreate, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    project = await project_service.create_project(
        session,
        topic=body.topic,
        notes=body.notes,
        requirements=body.requirements.model_dump(),
    )
    return {"project": project}


@router.get("/{project_id}")
async def get_project(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    return {"project": await project_service.project_detail(session, project_id)}


@router.put("/{project_id}")
async def update_project(
    project_id: str, body: ProjectUpdate, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    project = await project_service.update_project(session, project_id, body)
    return {"project": project}


@router.delete("/{project_id}")
async def delete_project(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    await project_service.delete_project(session, project_id)
    return {"ok": True}
