"""用量统计接口：按项目汇总模型调用次数与 token。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import NotFoundError
from app.models import Project
from app.services import usage as usage_service

router = APIRouter(prefix="/projects", tags=["usage"])


@router.get("/{project_id}/usage")
async def get_project_usage(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    if await session.get(Project, project_id) is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    return {"usage": await usage_service.project_usage(session, project_id)}
