from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import ConflictError
from app.models import Job, JobEvent
from app.services import jobs as job_service
from app.services import projects as project_service


async def test_cancel_queued_job_via_service(database: Any):
    factory: async_sessionmaker[AsyncSession] = database.session_factory
    async with factory() as session:
        project = await project_service.create_project(session, topic="t")
        job, created = await job_service.create_job(
            session, project_id=project["id"], step="research"
        )
        assert created is True

        canceled = await job_service.cancel_job(session, None, job.id)
        assert canceled["status"] == "canceled"

        events = await job_service.list_events(session, job.id)
        assert [(e.seq, e.event) for e in events] == [(1, "canceled")]

        # 取消后项目可以再次创建任务
        job2, created2 = await job_service.create_job(
            session, project_id=project["id"], step="research"
        )
        assert created2 is True and job2.id != job.id


async def test_job_serialization_and_events_order(database: Any):
    factory: async_sessionmaker[AsyncSession] = database.session_factory
    async with factory() as session:
        project = await project_service.create_project(session, topic="t")
        job, _ = await job_service.create_job(session, project_id=project["id"], step="content")
        for i in range(5):
            await job_service.append_event(session, job.id, "progress", {"i": i})
        events = await job_service.list_events(session, job.id)
        assert [e.seq for e in events] == [1, 2, 3, 4, 5]
        tail = await job_service.list_events(session, job.id, after=3)
        assert [e.seq for e in tail] == [4, 5]

        leaks = (await session.execute(select(JobEvent))).scalars().all()
        assert len(leaks) == 5
        reloaded = await session.get(Job, job.id)
        assert reloaded is not None
        assert reloaded.attempts == 0


async def test_cancel_finished_job_conflict(database: Any):
    factory = database.session_factory
    async with factory() as session:
        project = await project_service.create_project(session, topic="t")
        job, _ = await job_service.create_job(session, project_id=project["id"], step="content")
        job.status = "succeeded"
        await session.commit()
        try:
            await job_service.cancel_job(session, None, job.id)
            raise AssertionError("expected ConflictError")
        except ConflictError as e:
            assert e.code == "job_finished"


async def test_retry_only_for_failed_or_canceled(database: Any):
    factory = database.session_factory
    async with factory() as session:
        project = await project_service.create_project(session, topic="t")
        job, _ = await job_service.create_job(session, project_id=project["id"], step="content")
        try:
            await job_service.retry_job(session, job.id)
            raise AssertionError("expected ConflictError")
        except ConflictError as e:
            assert e.code == "job_not_retryable"
        job.status = "failed"
        await session.commit()
        new_job = await job_service.retry_job(session, job.id)
        assert new_job.id != job.id and new_job.status == "queued"
