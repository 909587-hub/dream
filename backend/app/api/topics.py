"""首页选题推荐接口：按行业实时检索最新动态，结合偏好与热榜推荐可写的选题。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import enforce_rate_limit
from app.db import get_session
from app.errors import BadRequestError
from app.models import Project
from app.pipeline import topics as topics_pipeline
from app.services.topic_profile import (
    TopicProfile,
    load_profile,
    normalize_profile,
    save_profile,
)
from app.services.topic_stats import summarize_history
from app.settings import get_settings

router = APIRouter(prefix="/topics", tags=["topics"])


class TopicSuggestRequest(BaseModel):
    industry: str = ""
    includeHot: bool | None = None
    limit: int | None = None
    exclude: list[str] | None = None


class TopicPlanRequest(BaseModel):
    topics: list[dict[str, Any]] = []
    mode: str = "combine"
    parts: int | None = None
    industry: str = ""


def _profile_path(request: Request) -> Path:
    path = getattr(request.app.state, "topic_profile_path", None)
    if isinstance(path, Path):
        return path
    return get_settings().data_dir / "topic_profile.json"


@router.get("/profile")
async def get_profile(request: Request) -> dict[str, Any]:
    profile = load_profile(_profile_path(request))
    return {"profile": profile.model_dump()}


@router.put("/profile")
async def put_profile(body: dict[str, Any], request: Request) -> dict[str, Any]:
    try:
        profile = normalize_profile(body)
    except ValueError as e:
        raise BadRequestError(str(e) or "选题偏好不合法") from e
    saved = save_profile(_profile_path(request), profile)
    return {"profile": saved.model_dump()}


async def _recent_history(session: AsyncSession) -> list[dict[str, Any]]:
    """最近 30 天项目的选题与关键词，用于历史降权。"""
    now = datetime.now(UTC).replace(tzinfo=None)
    cutoff = now.replace(microsecond=0) - timedelta(days=30)
    rows = (
        (
            await session.execute(
                select(Project)
                .where(Project.created_at >= cutoff)
                .order_by(Project.created_at.desc())
            )
        )
        .scalars()
        .all()
    )
    history: list[dict[str, Any]] = []
    for p in rows:
        days = max(0.0, (now - p.created_at).total_seconds() / 86400.0)
        meta = (p.requirements or {}).get("topicMeta")
        keywords = (
            [str(k) for k in meta.get("keywords") or [] if str(k).strip()]
            if isinstance(meta, dict)
            else []
        )
        history.append({"topic": p.topic, "keywords": keywords, "days": days})
    return history


@router.get("/history-stats")
async def get_history_stats(session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    rows = (
        (await session.execute(select(Project).order_by(Project.created_at.desc()))).scalars().all()
    )
    projects = [
        {
            "topic": p.topic,
            "meta": (p.requirements or {}).get("topicMeta")
            if isinstance(p.requirements, dict)
            else None,
        }
        for p in rows
    ]
    return {"stats": summarize_history(projects)}


async def _all_history_stats(session: AsyncSession) -> dict[str, Any]:
    rows = (await session.execute(select(Project))).scalars().all()
    projects = [
        {
            "topic": p.topic,
            "meta": (p.requirements or {}).get("topicMeta")
            if isinstance(p.requirements, dict)
            else None,
        }
        for p in rows
    ]
    return summarize_history(projects)


@router.post("/suggest")
async def suggest_topics(
    body: TopicSuggestRequest,
    request: Request,
    _rate: None = Depends(enforce_rate_limit),
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    profile: TopicProfile = load_profile(_profile_path(request))
    history = await _recent_history(session)
    history_stats = await _all_history_stats(session)
    try:
        return await topics_pipeline.run_topic_suggest(
            industry=body.industry,
            profile=profile,
            include_hot=body.includeHot,
            limit=body.limit,
            history=history,
            exclude=body.exclude,
            history_stats=history_stats,
        )
    except ValueError as e:
        raise BadRequestError(str(e) or "请求参数不合法") from e


@router.post("/plan")
async def plan_topics(
    body: TopicPlanRequest,
    request: Request,
    _rate: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    profile: TopicProfile = load_profile(_profile_path(request))
    try:
        return await topics_pipeline.run_topic_plan(
            body.topics,
            mode=body.mode,
            parts=body.parts,
            profile=profile,
            industry=body.industry,
        )
    except ValueError as e:
        raise BadRequestError(str(e) or "请求参数不合法") from e
