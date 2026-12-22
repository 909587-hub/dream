"""任务（job）的创建、查询、事件记录、取消与重试。"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Any, cast

from sqlalchemy import func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.errors import ConflictError, NotFoundError
from app.models import Job, JobEvent, Project, iso, utcnow

if TYPE_CHECKING:
    from app.workers.runner import JobRunner

ACTIVE_STATUSES: tuple[str, ...] = ("queued", "running")
TERMINAL_STATUSES: tuple[str, ...] = ("succeeded", "failed", "canceled")
TERMINAL_EVENTS: frozenset[str] = frozenset({"done", "error", "canceled"})


def new_job_id() -> str:
    return "j" + uuid.uuid4().hex[:16]


def serialize_job(job: Job) -> dict[str, Any]:
    return {
        "id": job.id,
        "projectId": job.project_id,
        "step": job.step,
        "status": job.status,
        "params": job.params or {},
        "result": job.result,
        "error": job.error,
        "attempts": job.attempts,
        "maxAttempts": job.max_attempts,
        "createdAt": iso(job.created_at),
        "startedAt": iso(job.started_at),
        "finishedAt": iso(job.finished_at),
    }


async def get_job_or_404(session: AsyncSession, job_id: str) -> Job:
    job = await session.get(Job, job_id)
    if job is None:
        raise NotFoundError(f"任务 {job_id} 不存在")
    return job


async def active_job_for_project(session: AsyncSession, project_id: str) -> Job | None:
    """该项目当前进行中（queued/running）的任务；没有则返回 None。"""
    row = (
        (
            await session.execute(
                select(Job)
                .where(Job.project_id == project_id, Job.status.in_(ACTIVE_STATUSES))
                .order_by(Job.created_at)
            )
        )
        .scalars()
        .first()
    )
    return row


async def create_job(
    session: AsyncSession,
    *,
    project_id: str,
    step: str,
    params: dict[str, Any] | None = None,
    idempotency_key: str | None = None,
    max_attempts: int = 3,
) -> tuple[Job, bool]:
    """创建任务。返回 (job, created)。

    - 带相同 idempotency_key 的已有任务直接返回（created=False）
    - 同一项目同一时间只允许一个 queued/running 任务，否则 409
    """
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")

    if idempotency_key:
        existing = (
            await session.execute(
                select(Job).where(
                    Job.project_id == project_id, Job.idempotency_key == idempotency_key
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing, False

    active = (
        (
            await session.execute(
                select(Job)
                .where(Job.project_id == project_id, Job.status.in_(ACTIVE_STATUSES))
                .order_by(Job.created_at)
            )
        )
        .scalars()
        .first()
    )
    if active is not None:
        raise ConflictError(
            "job_conflict",
            "该项目有正在进行的任务，请等待完成或取消后再试",
            {"job_id": active.id},
        )

    job = Job(
        id=new_job_id(),
        project_id=project_id,
        step=step,
        params=params or {},
        status="queued",
        max_attempts=max_attempts,
        idempotency_key=idempotency_key,
    )
    session.add(job)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        if idempotency_key:
            existing = (
                await session.execute(
                    select(Job).where(
                        Job.project_id == project_id, Job.idempotency_key == idempotency_key
                    )
                )
            ).scalar_one_or_none()
            if existing is not None:
                return existing, False
        raise
    await session.refresh(job)
    return job, True


async def append_event(
    session: AsyncSession, job_id: str, event: str, payload: dict[str, Any]
) -> JobEvent:
    max_seq = (
        await session.execute(select(func.max(JobEvent.seq)).where(JobEvent.job_id == job_id))
    ).scalar()
    ev = JobEvent(
        job_id=job_id,
        seq=int(max_seq or 0) + 1,
        event=event,
        payload=payload,
    )
    session.add(ev)
    await session.commit()
    return ev


async def list_events(session: AsyncSession, job_id: str, after: int = 0) -> list[JobEvent]:
    rows = (
        (
            await session.execute(
                select(JobEvent)
                .where(JobEvent.job_id == job_id, JobEvent.seq > after)
                .order_by(JobEvent.seq)
            )
        )
        .scalars()
        .all()
    )
    return list(rows)


async def cancel_job(
    session: AsyncSession, runner: JobRunner | None, job_id: str
) -> dict[str, Any]:
    job = await get_job_or_404(session, job_id)
    if job.status in TERMINAL_STATUSES:
        raise ConflictError(
            "job_finished", f"任务已结束（{job.status}），无法取消", {"job_id": job.id}
        )

    if job.status == "queued":
        res = await session.execute(
            update(Job)
            .where(Job.id == job_id, Job.status == "queued")
            .values(status="canceled", finished_at=utcnow())
        )
        await session.commit()
        if cast(CursorResult[Any], res).rowcount:
            await append_event(
                session, job_id, "canceled", {"job_id": job_id, "status": "canceled"}
            )
            if runner is not None:
                runner.signal(job_id)
        elif runner is not None:
            # 状态刚好被 worker 抢走，按运行中取消处理
            await runner.cancel(job_id)
    elif runner is not None:
        await runner.cancel(job_id)

    refreshed = await session.get(Job, job_id, populate_existing=True)
    if refreshed is None:
        raise NotFoundError(f"任务 {job_id} 不存在")
    return serialize_job(refreshed)


async def retry_job(session: AsyncSession, job_id: str) -> Job:
    old = await get_job_or_404(session, job_id)
    if old.status not in ("failed", "canceled"):
        raise ConflictError(
            "job_not_retryable",
            f"只有失败或已取消的任务可以重试（当前状态：{old.status}）",
            {"job_id": old.id},
        )
    job, _ = await create_job(
        session,
        project_id=old.project_id,
        step=old.step,
        params=dict(old.params or {}),
        max_attempts=old.max_attempts,
    )
    return job
