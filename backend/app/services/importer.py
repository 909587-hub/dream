"""把旧版 data/projects/*.json 导入 SQLite（projects + artifacts）。"""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Artifact, Project, utcnow
from app.services.projects import normalize_requirements

# 旧项目 JSON 字段 -> 产物步骤
FIELD_TO_STEP: dict[str, str] = {
    "research": "research",
    "outline": "outline",
    "article": "content",
    "illustrations": "illustrate",
    "layout": "layout",
    "cover": "cover",
}


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        dt = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone(UTC).replace(tzinfo=None)
    return dt


async def _import_one(
    session: AsyncSession, raw: dict[str, Any], fallback_id: str, overwrite: bool
) -> str:
    """返回 imported / skipped。"""
    project_id = str(raw.get("id") or fallback_id).strip()
    topic = str(raw.get("topic") or "").strip()
    if not project_id or not topic:
        raise ValueError("缺少 id 或 topic")

    existing = await session.get(Project, project_id)
    if existing is not None and not overwrite:
        return "skipped"

    created_at = _parse_dt(raw.get("createdAt")) or utcnow()
    updated_at = _parse_dt(raw.get("updatedAt")) or created_at

    if existing is None:
        session.add(
            Project(
                id=project_id,
                topic=topic,
                notes=str(raw.get("notes") or ""),
                requirements=normalize_requirements(raw.get("requirements")),
                created_at=created_at,
                updated_at=updated_at,
            )
        )
    else:
        existing.topic = topic
        existing.notes = str(raw.get("notes") or "")
        existing.requirements = normalize_requirements(raw.get("requirements"))
        existing.created_at = created_at
        existing.updated_at = updated_at
        await session.execute(delete(Artifact).where(Artifact.project_id == project_id))

    for field, step in FIELD_TO_STEP.items():
        data = raw.get(field)
        if data is None:
            continue
        session.add(Artifact(project_id=project_id, step=step, version=1, data=data))

    await session.commit()
    return "imported"


async def import_projects(
    session_factory: async_sessionmaker[AsyncSession],
    source_dir: Path,
    *,
    overwrite: bool = False,
) -> dict[str, Any]:
    files = sorted(source_dir.glob("*.json")) if source_dir.exists() else []
    report: dict[str, Any] = {"total": len(files), "imported": 0, "skipped": 0, "failed": []}
    for file in files:
        try:
            raw = json.loads(file.read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise ValueError("顶层不是 JSON 对象")
        except Exception as e:  # noqa: BLE001
            report["failed"].append({"file": file.name, "error": str(e)})
            continue
        try:
            async with session_factory() as session:
                outcome = await _import_one(session, raw, file.stem, overwrite)
            report[outcome] += 1
        except Exception as e:  # noqa: BLE001
            report["failed"].append({"file": file.name, "error": str(e)})
    return report


async def find_existing_ids(
    session_factory: async_sessionmaker[AsyncSession],
) -> list[str]:
    async with session_factory() as session:
        return list((await session.execute(select(Project.id))).scalars().all())
