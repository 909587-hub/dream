"""同步接口：保存大纲、排版、换图、选封面、导出与预览。"""

from __future__ import annotations

import copy
from typing import Any
from urllib.parse import quote

from fastapi import APIRouter, Depends
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import get_session
from app.errors import BadRequestError, NotFoundError
from app.models import Project
from app.pipeline.layout import run_layout
from app.pipeline.outline import normalize_outline
from app.services import artifacts as artifact_service
from app.services.projects import project_detail

router = APIRouter(tags=["pipeline"])


class OutlineSaveRequest(BaseModel):
    outline: dict[str, Any] = Field(default_factory=dict)


class LayoutRequest(BaseModel):
    options: dict[str, Any] = Field(default_factory=dict)


class ChooseImageRequest(BaseModel):
    candidateId: str | None = None


class ChooseCoverRequest(BaseModel):
    variantId: str | None = None


async def _load(session: AsyncSession, project_id: str) -> tuple[Project, dict[str, Any]]:
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    arts = await artifact_service.current_fields(session, project_id)
    return project, arts


def _chosen_cover(cover: Any) -> dict[str, Any] | None:
    if not isinstance(cover, dict):
        return None
    chosen_id = cover.get("chosenId")
    return next((v for v in cover.get("variants") or [] if v.get("id") == chosen_id), None)


def _attachment_name(project: Project, arts: dict[str, Any], ext: str) -> str:
    outline = arts.get("outline")
    title = (outline.get("title") if isinstance(outline, dict) else None) or project.topic
    return quote(str(title), safe="!'()*-._~") + ext


# ---------- 第 2 步：保存前端编辑后的大纲 ----------


@router.put("/projects/{project_id}/outline")
async def save_outline(
    project_id: str,
    body: OutlineSaveRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _load(session, project_id)
    try:
        outline = await normalize_outline(body.outline)
    except ValueError as e:
        raise BadRequestError(str(e)) from e
    await artifact_service.save_artifact(session, project_id, "outline", outline)
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 4 步：换图 ----------


@router.put("/projects/{project_id}/illustrate/{section_id}/choose")
async def choose_illustration(
    project_id: str,
    section_id: str,
    body: ChooseImageRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    illustrations = arts.get("illustrations")
    if not isinstance(illustrations, dict):
        raise NotFoundError("章节不存在")
    illustrations = copy.deepcopy(illustrations)
    sections = illustrations.get("sections") or []
    sec = next((s for s in sections if s.get("sectionId") == section_id), None)
    if sec is None:
        raise NotFoundError("章节不存在")
    sec["chosenId"] = body.candidateId or None

    # 换了图，排版要重做；封面保留
    await artifact_service.save_artifact(
        session, project_id, "illustrate", illustrations, invalidate_downstream=False
    )
    await artifact_service.delete_artifacts(session, project_id, ["layout"])
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 5 步：排版 ----------


@router.post("/projects/{project_id}/layout")
async def layout_project(
    project_id: str,
    body: LayoutRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    article = arts.get("article")
    if not article:
        raise BadRequestError("请先生成正文")
    options = (body.options if body else None) or {}
    layout = run_layout(
        article,
        arts.get("illustrations"),
        arts.get("research"),
        _chosen_cover(arts.get("cover")),
        options,
    )
    await artifact_service.save_artifact(
        session, project_id, "layout", layout, invalidate_downstream=False
    )
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 6 步：选封面 ----------


@router.put("/projects/{project_id}/cover/choose")
async def choose_cover(
    project_id: str,
    body: ChooseCoverRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    cover = arts.get("cover")
    if not isinstance(cover, dict):
        raise BadRequestError("还没有封面")
    cover = copy.deepcopy(cover)
    cover["chosenId"] = body.variantId or None
    await artifact_service.save_artifact(
        session, project_id, "cover", cover, invalidate_downstream=False
    )

    existing_layout = arts.get("layout")
    article = arts.get("article")
    if isinstance(existing_layout, dict) and article:
        new_layout = run_layout(
            article,
            arts.get("illustrations"),
            arts.get("research"),
            _chosen_cover(cover),
            {"theme": existing_layout.get("theme")},
        )
        await artifact_service.save_artifact(
            session, project_id, "layout", new_layout, invalidate_downstream=False
        )

    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 导出与预览 ----------


@router.get("/projects/{project_id}/export.html")
async def export_html(project_id: str, session: AsyncSession = Depends(get_session)) -> Response:
    project, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    return Response(
        content=layout.get("html") or "",
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_attachment_name(project, arts, ".html")}"'
            )
        },
    )


@router.get("/projects/{project_id}/export.md")
async def export_markdown(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> Response:
    project, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    return Response(
        content=layout.get("markdown") or "",
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_attachment_name(project, arts, ".md")}"'
            )
        },
    )


@router.get("/projects/{project_id}/preview")
async def preview(project_id: str, session: AsyncSession = Depends(get_session)) -> HTMLResponse:
    _, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    return HTMLResponse(layout.get("html") or "")
