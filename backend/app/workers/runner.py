"""持久化任务执行器：单进程 asyncio worker。

- 任务状态存 jobs 表，事件存 job_events 表（SSE 可按序号重放/续传）
- 同一项目同一时间只允许一个任务（在创建任务时约束）
- handler 返回的数据作为该步骤的新产物（artifact）落库，并清掉下游失效产物
- 支持取消（取消运行中的 asyncio task）与失败自动重试（指数退避）
- 启动时把上次残留的 running 任务标为 failed，可重试
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from datetime import timedelta
from typing import Any, cast

from sqlalchemy import select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models import Job, iso, utcnow
from app.services import artifacts as artifact_service
from app.services import jobs as job_service
from app.services import skill_runs as skill_run_service
from app.services import usage as usage_service
from app.workers.context import JobContext
from app.workers.errors import RetryableError
from app.workers.registry import get_handler

logger = logging.getLogger(__name__)


def _duration_ms(started: Any, finished: Any) -> int | None:
    if started is None or finished is None:
        return None
    return int((finished - started).total_seconds() * 1000)


class JobRunner:
    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        retry_base_delay: float = 2.0,
        poll_interval: float = 0.5,
    ) -> None:
        self._session_factory = session_factory
        self._retry_base_delay = retry_base_delay
        self._poll_interval = poll_interval
        self._loop_task: asyncio.Task[None] | None = None
        self._stopping = False
        self._wake = asyncio.Event()
        self._running: dict[str, asyncio.Task[None]] = {}
        self._signals: dict[str, asyncio.Event] = {}

    # ---------- 生命周期 ----------

    async def start(self) -> None:
        await self._recover_stale()
        self._loop_task = asyncio.create_task(self._loop(), name="job-runner")

    async def stop(self) -> None:
        self._stopping = True
        self._wake.set()
        if self._loop_task is not None:
            self._loop_task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._loop_task
            self._loop_task = None
        running = list(self._running.values())
        for task in running:
            task.cancel()
        if running:
            await asyncio.gather(*running, return_exceptions=True)

    def wake(self) -> None:
        """有新任务入队时唤醒轮询循环。"""
        self._wake.set()

    # ---------- SSE 订阅信号 ----------

    def signal_for(self, job_id: str) -> asyncio.Event:
        ev = self._signals.get(job_id)
        if ev is None:
            ev = asyncio.Event()
            self._signals[job_id] = ev
        return ev

    def signal(self, job_id: str) -> None:
        """唤醒当前所有等待该任务的订阅者，并换一个新信号。"""
        ev = self._signals.get(job_id)
        if ev is not None:
            ev.set()
        self._signals[job_id] = asyncio.Event()

    # ---------- 队列循环 ----------

    async def _loop(self) -> None:
        while not self._stopping:
            self._wake.clear()
            job_id: str | None = None
            try:
                job_id = await self._claim_next()
            except Exception:  # noqa: BLE001
                logger.exception("claim next job failed")
            if job_id is None:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._wake.wait(), timeout=self._poll_interval)
                continue
            task = asyncio.create_task(self._run_job(job_id), name=f"job:{job_id}")
            self._running[job_id] = task
            task.add_done_callback(lambda _t, jid=job_id: self._running.pop(jid, None))

    async def _claim_next(self) -> str | None:
        now = utcnow()
        async with self._session_factory() as session:
            stmt = (
                select(Job.id)
                .where(Job.status == "queued")
                .where((Job.next_run_at.is_(None)) | (Job.next_run_at <= now))
                .order_by(Job.created_at)
                .limit(1)
            )
            job_id = (await session.execute(stmt)).scalars().first()
            if not job_id:
                return None
            res = await session.execute(
                update(Job)
                .where(Job.id == job_id, Job.status == "queued")
                .values(
                    status="running",
                    started_at=now,
                    attempts=Job.attempts + 1,
                    next_run_at=None,
                )
            )
            await session.commit()
            return job_id if cast(CursorResult[Any], res).rowcount else None

    async def _run_job(self, job_id: str) -> None:
        async with self._session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status != "running":
                return
            step = job.step
            project_id = job.project_id
            params = dict(job.params or {})

        handler = get_handler(step)
        if handler is None:
            await self._finish_failed(job_id, f"步骤 {step} 暂不可用，无法执行")
            return

        # 真正执行前记录本次实际提交的 Skill 快照；快照失败不影响任务本身
        try:
            async with self._session_factory() as session:
                await skill_run_service.record_job_start(session, job_id)
        except Exception:  # noqa: BLE001
            logger.exception("skill_snapshot_failed", extra={"jobId": job_id, "step": step})

        ctx = JobContext(
            job_id=job_id,
            project_id=project_id,
            step=step,
            params=params,
            session_factory=self._session_factory,
            emit_fn=lambda event, payload: self._emit(job_id, event, payload),
        )

        logger.info("job_started", extra={"jobId": job_id, "projectId": project_id, "step": step})
        with usage_service.collect_usage() as records:
            try:
                result = await handler(ctx)
            except asyncio.CancelledError:
                await self._persist_usage(project_id, job_id, records)
                if self._stopping:
                    await self._finish_failed(job_id, "服务停止，任务中断")
                else:
                    await self._finish_canceled(job_id)
                return
            except RetryableError as e:
                await self._persist_usage(project_id, job_id, records)
                await self._handle_retry(job_id, str(e) or "临时错误")
                return
            except Exception as e:  # noqa: BLE001
                logger.exception(
                    "job_crashed",
                    extra={"jobId": job_id, "projectId": project_id, "step": step},
                )
                await self._persist_usage(project_id, job_id, records)
                await self._finish_failed(job_id, str(e) or type(e).__name__)
                return
        await self._persist_usage(project_id, job_id, records)
        await self._finish_succeeded(job_id, result)

    async def _persist_usage(
        self, project_id: str, job_id: str, records: list[usage_service.UsageRecord]
    ) -> None:
        """把本次执行（含失败/取消）已经产生的模型调用用量落库；写失败不影响任务结果。"""
        if not records:
            return
        try:
            async with self._session_factory() as session:
                await usage_service.save_usage(
                    session, project_id=project_id, job_id=job_id, records=records
                )
        except Exception:  # noqa: BLE001
            logger.exception("usage_persist_failed", extra={"jobId": job_id})

    async def _emit(self, job_id: str, event: str, payload: dict[str, Any]) -> None:
        async with self._session_factory() as session:
            await job_service.append_event(session, job_id, event, payload)
        self.signal(job_id)

    async def _finish_succeeded(self, job_id: str, data: Any) -> None:
        try:
            async with self._session_factory() as session:
                job = await session.get(Job, job_id)
                if job is None or job.status != "running":
                    return
                artifact = await artifact_service.save_artifact(
                    session,
                    job.project_id,
                    job.step,
                    data,
                    invalidate_downstream=job.step in artifact_service.INVALIDATING_STEPS,
                )
                job.status = "succeeded"
                job.result = {"artifactVersion": artifact.version}
                job.error = None
                job.finished_at = utcnow()
                await skill_run_service.finish_run(
                    session, job_id, status="succeeded", artifact_version=artifact.version
                )
                await session.commit()
                await job_service.append_event(
                    session,
                    job_id,
                    "done",
                    {"job_id": job_id, "status": "succeeded", "result": job.result},
                )
                logger.info(
                    "job_succeeded",
                    extra={
                        "jobId": job_id,
                        "projectId": job.project_id,
                        "step": job.step,
                        "durationMs": _duration_ms(job.started_at, job.finished_at),
                    },
                )
        finally:
            self.signal(job_id)

    async def _finish_failed(self, job_id: str, message: str) -> None:
        try:
            async with self._session_factory() as session:
                job = await session.get(Job, job_id)
                if job is None or job.status != "running":
                    return
                job.status = "failed"
                job.error = message
                job.finished_at = utcnow()
                await skill_run_service.finish_run(session, job_id, status="failed", error=message)
                await session.commit()
                await job_service.append_event(
                    session,
                    job_id,
                    "error",
                    {"job_id": job_id, "status": "failed", "error": message},
                )
                logger.warning(
                    "job_failed",
                    extra={
                        "jobId": job_id,
                        "projectId": job.project_id,
                        "step": job.step,
                        "error": message,
                        "durationMs": _duration_ms(job.started_at, job.finished_at),
                    },
                )
        finally:
            self.signal(job_id)

    async def _finish_canceled(self, job_id: str) -> None:
        try:
            async with self._session_factory() as session:
                job = await session.get(Job, job_id)
                if job is None or job.status != "running":
                    return
                job.status = "canceled"
                job.finished_at = utcnow()
                await skill_run_service.finish_run(session, job_id, status="canceled")
                await session.commit()
                await job_service.append_event(
                    session,
                    job_id,
                    "canceled",
                    {"job_id": job_id, "status": "canceled"},
                )
                logger.info(
                    "job_canceled",
                    extra={
                        "jobId": job_id,
                        "projectId": job.project_id,
                        "step": job.step,
                        "durationMs": _duration_ms(job.started_at, job.finished_at),
                    },
                )
        finally:
            self.signal(job_id)

    async def _handle_retry(self, job_id: str, message: str) -> None:
        requeued = False
        async with self._session_factory() as session:
            job = await session.get(Job, job_id)
            if job is None or job.status != "running":
                return
            if job.attempts < job.max_attempts:
                delay = self._retry_base_delay * (2 ** max(0, job.attempts - 1))
                job.status = "queued"
                job.error = message
                job.next_run_at = utcnow() + timedelta(seconds=delay)
                await skill_run_service.mark_retrying(session, job_id, error=message)
                await session.commit()
                await job_service.append_event(
                    session,
                    job_id,
                    "retry",
                    {
                        "job_id": job_id,
                        "attempt": job.attempts,
                        "maxAttempts": job.max_attempts,
                        "nextRunAt": iso(job.next_run_at),
                        "error": message,
                    },
                )
                requeued = True
                self.wake()
                self.signal(job_id)
        if not requeued:
            await self._finish_failed(job_id, message)

    async def cancel(self, job_id: str) -> None:
        """取消运行中的任务（等待任务完成收尾）。"""
        task = self._running.get(job_id)
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    async def _recover_stale(self) -> None:
        """服务启动时把上次残留的 running 任务标记为失败（可重试）。"""
        now = utcnow()
        async with self._session_factory() as session:
            ids = list(
                (await session.execute(select(Job.id).where(Job.status == "running")))
                .scalars()
                .all()
            )
            if not ids:
                return
            await session.execute(
                update(Job)
                .where(Job.id.in_(ids))
                .values(status="failed", error="服务重启，任务中断", finished_at=now)
            )
            await skill_run_service.mark_stale(session, ids, "服务重启，任务中断")
            await session.commit()
            for jid in ids:
                await job_service.append_event(
                    session,
                    jid,
                    "error",
                    {"job_id": jid, "status": "failed", "error": "服务重启，任务中断"},
                )
                self.signal(jid)
