"""项目 CRUD 与序列化（输出结构与旧版项目 JSON 保持兼容）。"""

from __future__ import annotations

import random
import time
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import NotFoundError
from app.pipeline.article_types import AUTO, normalize_article_type
from app.models import Artifact, Asset, Job, JobEvent, Project, iso, utcnow
from app.schemas import ProjectUpdate
from app.services.artifacts import STEP_FIELDS, STEPS, current_artifacts

_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _b36(n: int) -> str:
    if n == 0:
        return "0"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = _B36[r] + out
    return out


def new_project_id() -> str:
    return f"p{_b36(int(time.time() * 1000))}{_b36(random.randrange(0, 1296)).rjust(2, '0')}"  # noqa: S311


def _normalize_topic_meta(raw: Any) -> dict[str, Any] | None:
    """选题元信息（来自「用这个选题」）：只保留合法字段，非法输入返回 None。"""
    if not isinstance(raw, dict):
        return None
    keywords_raw = raw.get("keywords")
    keywords = [
        str(k).strip()[:50]
        for k in (keywords_raw if isinstance(keywords_raw, list) else [])
        if str(k).strip()
    ][:10]
    meta: dict[str, Any] = {"keywords": keywords}
    ttype = str(raw.get("type") or "").strip()
    if ttype in ("hot", "evergreen", "highfreq"):
        meta["type"] = ttype
    framework = str(raw.get("framework") or "").strip()
    if framework in ("痛点型", "故事型", "清单型", "对比型", "热点解读型"):
        meta["framework"] = framework
    score_value: Any = raw.get("score")
    try:
        score = float(score_value)
    except (TypeError, ValueError):
        score = None
    if score is not None and score == score and -1e9 < score < 1e9:
        meta["score"] = max(0.0, min(10.0, round(score, 1)))
    return meta


def normalize_requirements(req: dict[str, Any] | None) -> dict[str, Any]:
    req = req or {}
    try:
        words = int(req.get("words") or 0) or 2000
    except (TypeError, ValueError):
        words = 2000
    topic_meta = _normalize_topic_meta(req.get("topicMeta"))
    article_type = normalize_article_type(req.get("articleType"))
    return {
        "words": words,
        "extra": str(req.get("extra") or ""),
        **({"articleType": article_type} if article_type != AUTO else {}),
        **({"author": req["author"]} if req.get("author") else {}),
        **({"brief": req["brief"]} if (req.get("brief") or {}).get("theme", "").strip() else {}),
        **({"topicMeta": topic_meta} if topic_meta is not None else {}),
    }


def _step_count(fields: dict[str, Any]) -> int:
    return sum(1 for name in STEP_FIELDS.values() if fields.get(name) is not None)


def _build_detail(project: Project, arts: dict[str, Any]) -> dict[str, Any]:
    fields: dict[str, Any] = {name: None for name in STEP_FIELDS.values()}
    for step, data in arts.items():
        if step in STEP_FIELDS:
            fields[STEP_FIELDS[step]] = data
    return {
        "id": project.id,
        "topic": project.topic,
        "notes": project.notes,
        "requirements": project.requirements,
        "createdAt": iso(project.created_at),
        "updatedAt": iso(project.updated_at),
        "step": _step_count(fields),
        **fields,
    }


async def _get_or_404(session: AsyncSession, project_id: str) -> Project:
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    return project


async def create_project(
    session: AsyncSession,
    *,
    topic: str,
    notes: str = "",
    requirements: dict[str, Any] | None = None,
) -> dict[str, Any]:
    topic = (topic or "").strip()
    if not topic:
        raise ValueError("选题不能为空")
    project = Project(
        id=new_project_id(),
        topic=topic,
        notes=notes or "",
        requirements=normalize_requirements(requirements),
    )
    session.add(project)
    await session.commit()
    await session.refresh(project)
    return _build_detail(project, {})


async def project_detail(session: AsyncSession, project_id: str) -> dict[str, Any]:
    project = await _get_or_404(session, project_id)
    arts = await current_artifacts(session, project_id)
    return _build_detail(project, arts)


async def list_projects(session: AsyncSession) -> list[dict[str, Any]]:
    projects = (
        (await session.execute(select(Project).order_by(Project.updated_at.desc()))).scalars().all()
    )
    artifacts = (
        (await session.execute(select(Artifact).order_by(Artifact.project_id, Artifact.version)))
        .scalars()
        .all()
    )
    latest: dict[str, dict[str, Any]] = {}
    for art in artifacts:
        latest.setdefault(art.project_id, {})[art.step] = art.data

    out: list[dict[str, Any]] = []
    for p in projects:
        arts = latest.get(p.id, {})
        fields: dict[str, Any] = {name: None for name in STEP_FIELDS.values()}
        for step, data in arts.items():
            if step in STEP_FIELDS:
                fields[STEP_FIELDS[step]] = data
        outline = fields.get("outline")
        article = fields.get("article")
        cover = fields.get("cover")
        title = ""
        if isinstance(outline, dict):
            title = outline.get("title") or ""
        if not title and isinstance(article, dict):
            title = article.get("title") or ""
        out.append(
            {
                "id": p.id,
                "topic": p.topic,
                "title": title,
                "step": _step_count(fields),
                "topicConfirmed": bool(fields.get("research") or p.requirements.get("brief")),
                "words": (article.get("words") or 0) if isinstance(article, dict) else 0,
                "hasCover": bool(isinstance(cover, dict) and cover.get("chosenId")),
                "updatedAt": iso(p.updated_at),
            }
        )
    return out


async def update_project(
    session: AsyncSession, project_id: str, patch: ProjectUpdate
) -> dict[str, Any]:
    project = await _get_or_404(session, project_id)
    if patch.topic is not None:
        project.topic = patch.topic.strip()
    if patch.notes is not None:
        project.notes = patch.notes
    if patch.requirements is not None:
        project.requirements = normalize_requirements(patch.requirements.model_dump())
    project.updated_at = utcnow()
    await session.commit()
    await session.refresh(project)
    arts = await current_artifacts(session, project_id)
    return _build_detail(project, arts)


async def delete_project(session: AsyncSession, project_id: str) -> None:
    await _get_or_404(session, project_id)
    job_ids = select(Job.id).where(Job.project_id == project_id)
    await session.execute(delete(JobEvent).where(JobEvent.job_id.in_(job_ids)))
    await session.execute(delete(Job).where(Job.project_id == project_id))
    await session.execute(delete(Artifact).where(Artifact.project_id == project_id))
    await session.execute(delete(Asset).where(Asset.project_id == project_id))
    await session.execute(delete(Project).where(Project.id == project_id))
    await session.commit()


__all__ = [
    "STEPS",
    "create_project",
    "delete_project",
    "list_projects",
    "new_project_id",
    "normalize_requirements",
    "project_detail",
    "update_project",
]
