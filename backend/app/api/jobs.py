"""任务接口：启动步骤任务、查询状态、SSE 事件流（支持断线续传）、取消、重试。"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
from collections.abc import AsyncIterator
from typing import Any

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import enforce_rate_limit
from app.db import get_db, get_session
from app.errors import BadRequestError, NotFoundError, StepUnavailableError
from app.models import Job, Project
from app.schemas import StepRunRequest
from app.services import artifacts as artifact_service
from app.services import jobs as job_service
from app.workers.registry import get_handler

logger = logging.getLogger(__name__)
router = APIRouter(tags=["jobs"])

# 步骤对上游产物的硬性依赖（与旧版接口的 400 提示一致）
_STEP_PREREQS: dict[str, tuple[str, str]] = {
    "content": ("outline", "请先生成大纲"),
    "review": ("article", "请先生成正文"),
    "illustrate": ("article", "请先生成正文"),
    "cover": ("article", "请先生成正文"),
}

_SSE_HEADERS = {
    "Cache-Control": "no-cache",
    "Connection": "keep-alive",
    "X-Accel-Buffering": "no",
}


@router.post("/projects/{project_id}/steps/{step}", status_code=202)
async def run_step(
    project_id: str,
    step: str,
    request: Request,
    body: StepRunRequest | None = None,
    session: AsyncSession = Depends(get_session),
    _rate: None = Depends(enforce_rate_limit),
) -> JSONResponse:
    if step not in artifact_service.RUNNABLE_STEPS:
        raise NotFoundError(f"未知步骤 {step}")
    if get_handler(step) is None:
        raise StepUnavailableError(step)

    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    prereq = _STEP_PREREQS.get(step)
    if prereq is not None:
        need_field, message = prereq
        arts = await artifact_service.current_fields(session, project_id)
        if not arts.get(need_field):
            raise BadRequestError(message)

    payload = body or StepRunRequest()
    job, created = await job_service.create_job(
        session,
        project_id=project_id,
        step=step,
        params=payload.params(),
        idempotency_key=payload.idempotencyKey,
    )
    if created:
        runner = getattr(request.app.state, "runner", None)
        if runner is not None:
            runner.wake()
    return JSONResponse(
        status_code=202 if created else 200,
        content={"job_id": job.id, "job": job_service.serialize_job(job)},
    )


@router.get("/projects/{project_id}/active-job")
async def get_active_job(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    """前端刷新/重新打开项目时用它恢复 loading 状态并重新接上 SSE。"""
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    job = await job_service.active_job_for_project(session, project_id)
    return {"job": job_service.serialize_job(job) if job is not None else None}


@router.get("/jobs/{job_id}")
async def get_job(job_id: str, session: AsyncSession = Depends(get_session)) -> dict[str, Any]:
    job = await job_service.get_job_or_404(session, job_id)
    return {"job": job_service.serialize_job(job)}


@router.post("/jobs/{job_id}/cancel")
async def cancel_job(
    job_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    runner = getattr(request.app.state, "runner", None)
    job = await job_service.cancel_job(session, runner, job_id)
    return {"job": job}


@router.post("/jobs/{job_id}/retry", status_code=202)
async def retry_job(
    job_id: str, request: Request, session: AsyncSession = Depends(get_session)
) -> JSONResponse:
    old = await job_service.get_job_or_404(session, job_id)
    if get_handler(old.step) is None:
        raise StepUnavailableError(old.step)
    job = await job_service.retry_job(session, job_id)
    runner = getattr(request.app.state, "runner", None)
    if runner is not None:
        runner.wake()
    return JSONResponse(
        status_code=202,
        content={"job_id": job.id, "job": job_service.serialize_job(job)},
    )


@router.get("/jobs/{job_id}/events")
async def job_events(
    job_id: str,
    request: Request,
    after: int = 0,
    session: AsyncSession = Depends(get_session),
) -> StreamingResponse:
    await job_service.get_job_or_404(session, job_id)

    # 断线续传：优先用 Last-Event-ID 请求头（EventSource 自动带上）
    last_id = request.headers.get("last-event-id")
    if after == 0 and last_id:
        with contextlib.suppress(ValueError):
            after = max(0, int(last_id))

    runner = request.app.state.runner
    session_factory = get_db().session_factory

    def _format(ev: Any) -> str:
        payload = json.dumps(ev.payload or {}, ensure_ascii=False, separators=(",", ":"))
        return f"id: {ev.seq}\nevent: {ev.event}\ndata: {payload}\n\n"

    async def gen() -> AsyncIterator[str]:
        cursor = after
        while True:
            if await request.is_disconnected():
                return
            # 先拿到信号再查库，避免"查完库、开始等待之前"漏掉新事件
            signal = runner.signal_for(job_id)
            async with session_factory() as s:
                events = await job_service.list_events(s, job_id, after=cursor)
                status = None
                if not events:
                    job = await s.get(Job, job_id)
                    status = job.status if job is not None else "missing"

            if events:
                for ev in events:
                    cursor = ev.seq
                    yield _format(ev)
                    if ev.event in job_service.TERMINAL_EVENTS:
                        return
                continue

            if status in job_service.TERMINAL_STATUSES or status == "missing":
                return

            try:
                await asyncio.wait_for(signal.wait(), timeout=15)
            except TimeoutError:
                yield ": ping\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream", headers=_SSE_HEADERS)
