"""Skill 运行快照：任务开始时记录实际提交的输入、提示词、模型与参数，结束时更新状态与产物版本。"""

from __future__ import annotations

import logging
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Job, Project, SkillRun, iso, utcnow
from app.services import artifacts as artifact_service
from app.skills import registry

logger = logging.getLogger(__name__)

_SKILL_KEYS = ("key", "name", "version", "description", "step", "runnable")


def serialize_run(run: SkillRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "jobId": run.job_id,
        "projectId": run.project_id,
        "skill": run.skill,
        "skillVersion": run.skill_version,
        "status": run.status,
        "params": run.params or {},
        "snapshot": run.snapshot or {},
        "artifactVersion": run.artifact_version,
        "error": run.error,
        "createdAt": iso(run.created_at),
        "startedAt": iso(run.started_at),
        "finishedAt": iso(run.finished_at),
    }


async def _run_for_job(session: AsyncSession, job_id: str) -> SkillRun | None:
    return (
        await session.execute(select(SkillRun).where(SkillRun.job_id == job_id))
    ).scalar_one_or_none()


async def record_job_start(session: AsyncSession, job_id: str) -> SkillRun | None:
    """在任务真正开始执行时生成并保存 Skill 提交快照；同一 job 重试时覆盖为最新快照。"""
    job = await session.get(Job, job_id)
    if job is None:
        return None
    manifest = registry.get_manifest(job.step)
    if manifest is None:
        return None
    project = await session.get(Project, job.project_id)
    if project is None:
        return None
    arts = await artifact_service.current_fields(session, job.project_id)
    params = dict(job.params or {})
    try:
        snapshot = registry.build_preview(job.step, project, arts, params)
    except Exception as exc:  # noqa: BLE001 — 快照生成失败不影响真实执行
        logger.exception("skill_snapshot_failed", extra={"jobId": job.id, "step": job.step})
        snapshot = {
            "skill": {key: manifest.get(key) for key in _SKILL_KEYS},
            "ready": False,
            "inputs": [],
            "calls": [],
            "outputs": manifest.get("outputs", []),
            "warnings": [f"提交快照生成失败：{exc}"],
            "params": params,
            "notes": [],
        }

    version = str(manifest.get("version") or "")
    now = utcnow()
    run = await _run_for_job(session, job.id)
    if run is None:
        run = SkillRun(
            job_id=job.id,
            project_id=job.project_id,
            skill=job.step,
            skill_version=version,
            status="running",
            params=params,
            snapshot=snapshot,
            started_at=now,
        )
        session.add(run)
    else:
        run.skill_version = version
        run.status = "running"
        run.params = params
        run.snapshot = snapshot
        run.artifact_version = None
        run.error = None
        run.started_at = now
        run.finished_at = None
    await session.commit()
    await session.refresh(run)
    return run


async def finish_run(
    session: AsyncSession,
    job_id: str,
    *,
    status: str,
    artifact_version: int | None = None,
    error: str | None = None,
) -> SkillRun | None:
    run = await _run_for_job(session, job_id)
    if run is None:
        return None
    run.status = status
    run.artifact_version = artifact_version
    run.error = error
    run.finished_at = utcnow()
    return run


async def mark_retrying(session: AsyncSession, job_id: str, error: str | None = None) -> None:
    run = await _run_for_job(session, job_id)
    if run is None:
        return
    run.status = "queued"
    run.error = error
    run.finished_at = None


async def mark_stale(session: AsyncSession, job_ids: list[str], error: str) -> None:
    if not job_ids:
        return
    runs = (
        (
            await session.execute(
                select(SkillRun).where(
                    SkillRun.job_id.in_(job_ids),
                    SkillRun.status.in_(("queued", "running")),
                )
            )
        )
        .scalars()
        .all()
    )
    now = utcnow()
    for run in runs:
        run.status = "failed"
        run.error = error
        run.finished_at = now


async def list_runs(
    session: AsyncSession, project_id: str, *, skill: str | None = None, limit: int = 5
) -> list[SkillRun]:
    stmt = select(SkillRun).where(SkillRun.project_id == project_id)
    if skill:
        stmt = stmt.where(SkillRun.skill == skill)
    stmt = stmt.order_by(SkillRun.id.desc()).limit(limit)
    return list((await session.execute(stmt)).scalars().all())
