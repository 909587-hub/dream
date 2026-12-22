from __future__ import annotations

import asyncio
import threading
from typing import Any

from fastapi.testclient import TestClient

from app.db import reset_db
from app.main import create_app
from app.workers.errors import RetryableError
from tests.conftest import create_project, parse_sse, wait_job


def test_unknown_step_and_unavailable_step(client: TestClient):
    from app.workers.registry import get_handler, register_handler, unregister_handler

    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/steps/nope", json={})
    assert res.status_code == 404

    # 临时摘掉 research 的 handler，模拟"该步骤尚未注册"
    saved = get_handler("research")
    unregister_handler("research")
    try:
        res = client.post(f"/api/projects/{p['id']}/steps/research", json={})
        assert res.status_code == 501
        assert res.json()["error"]["code"] == "step_unavailable"
    finally:
        if saved is not None:
            register_handler("research", saved)


def test_job_runs_emits_progress_and_saves_artifact(client: TestClient, register):
    async def handler(ctx: Any) -> dict[str, Any]:
        await ctx.emit({"stage": "working", "p": 1})
        await asyncio.sleep(0.01)
        await ctx.emit({"stage": "working", "p": 2})
        return {"echo": ctx.params, "project": ctx.project_id}

    register("research", handler)
    p = create_project(client)

    res = client.post(f"/api/projects/{p['id']}/steps/research", json={"foo": "bar"})
    assert res.status_code == 202, res.text
    job_id = res.json()["job_id"]

    job = wait_job(client, job_id, ("succeeded",))
    assert job["attempts"] == 1
    assert job["result"] == {"artifactVersion": 1}
    assert job["params"] == {"foo": "bar"}

    # SSE：全部事件（含终止事件）
    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert [e["event"] for e in events] == ["progress", "progress", "done"]
    assert [e["id"] for e in events] == [1, 2, 3]
    assert events[0]["data"] == {"stage": "working", "p": 1}
    assert events[-1]["data"]["status"] == "succeeded"

    # 产物落库并映射到旧字段名
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["research"] == {"echo": {"foo": "bar"}, "project": p["id"]}
    assert detail["step"] == 1

    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["step"] == 1


def test_sse_replay_and_reconnect(client: TestClient, register):
    async def handler(ctx: Any) -> dict[str, Any]:
        await ctx.emit({"n": 1})
        await ctx.emit({"n": 2})
        return {"ok": True}

    register("research", handler)
    p = create_project(client)
    job_id = client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    # 断线重连：EventSource 会自动带 Last-Event-ID，只补发之后的事件
    res = client.get(f"/api/jobs/{job_id}/events", headers={"Last-Event-ID": "1"})
    events = parse_sse(res.text)
    assert [e["id"] for e in events] == [2, 3]
    assert [e["event"] for e in events] == ["progress", "done"]

    # 也支持 ?after= 查询参数
    events = parse_sse(client.get(f"/api/jobs/{job_id}/events?after=2").text)
    assert [e["id"] for e in events] == [3]

    # 从最新位置连接：已经结束的任务直接关闭流
    assert client.get(f"/api/jobs/{job_id}/events?after=3").text == ""


def test_conflict_and_idempotency_key(client: TestClient, register):
    async def slow(ctx: Any) -> dict[str, Any]:
        await ctx.emit({"stage": "waiting"})
        await asyncio.sleep(0.5)
        return {"done": True}

    register("research", slow)
    p = create_project(client)

    first = client.post(f"/api/projects/{p['id']}/steps/research", json={"idempotencyKey": "k1"})
    assert first.status_code == 202
    job_id = first.json()["job_id"]

    # 同一幂等键重复提交 → 返回同一个任务，不重复创建
    again = client.post(f"/api/projects/{p['id']}/steps/research", json={"idempotencyKey": "k1"})
    assert again.status_code == 200
    assert again.json()["job_id"] == job_id

    # 同一项目有进行中的任务 → 409
    conflict = client.post(f"/api/projects/{p['id']}/steps/research", json={})
    assert conflict.status_code == 409
    body = conflict.json()["error"]
    assert body["code"] == "job_conflict"
    assert body["details"]["job_id"] == job_id

    wait_job(client, job_id, ("succeeded",))


def test_cancel_running_job(client: TestClient, register):
    started = threading.Event()

    async def long_handler(ctx: Any) -> dict[str, Any]:
        await ctx.emit({"stage": "start"})
        started.set()
        await asyncio.sleep(10)
        return {"never": True}

    register("research", long_handler)
    p = create_project(client)
    job_id = client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"]
    wait_job(client, job_id, ("running",))
    assert started.wait(timeout=2), "handler 未开始执行"

    res = client.post(f"/api/jobs/{job_id}/cancel")
    assert res.status_code == 200
    assert res.json()["job"]["status"] == "canceled"

    job = client.get(f"/api/jobs/{job_id}").json()["job"]
    assert job["status"] == "canceled"

    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert events[-1]["event"] == "canceled"
    assert [e["event"] for e in events] == ["progress", "canceled"]

    # 已结束的任务不能再取消 / 重试
    assert client.post(f"/api/jobs/{job_id}/cancel").status_code == 409

    # 任务结束后可以重新创建同步骤任务
    async def quick(ctx: Any) -> dict[str, Any]:
        return {"ok": True}

    register("research", quick)
    assert client.post(f"/api/projects/{p['id']}/steps/research", json={}).status_code == 202


def test_retry_on_transient_error(client: TestClient, register):
    calls = {"n": 0}

    async def flaky(ctx: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RetryableError("临时限流")
        await ctx.emit({"stage": "second attempt"})
        return {"ok": True}

    register("research", flaky)
    p = create_project(client)
    job_id = client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"]

    job = wait_job(client, job_id, ("succeeded",), timeout=5)
    assert job["attempts"] == 2
    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert [e["event"] for e in events] == ["retry", "progress", "done"]
    assert events[0]["data"]["attempt"] == 1

    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["research"] == {"ok": True}


def test_failure_and_manual_retry(client: TestClient, register):
    calls = {"n": 0}

    async def bad_once(ctx: Any) -> dict[str, Any]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("boom")
        return {"recovered": True}

    register("research", bad_once)
    p = create_project(client)
    job_id = client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"]
    job = wait_job(client, job_id, ("failed",))
    assert job["error"] == "boom"
    assert job["attempts"] == 1  # 非 RetryableError 不自动重试

    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert events[-1]["event"] == "error"
    assert events[-1]["data"]["error"] == "boom"

    res = client.post(f"/api/jobs/{job_id}/retry")
    assert res.status_code == 202
    new_id = res.json()["job_id"]
    assert new_id != job_id

    job2 = wait_job(client, new_id, ("succeeded",))
    assert job2["step"] == "research"
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["research"] == {"recovered": True}

    # 成功的任务不可重试
    res = client.post(f"/api/jobs/{new_id}/retry")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "job_not_retryable"


def test_redo_step_invalidates_downstream(client: TestClient, register):
    async def research(ctx: Any) -> dict[str, Any]:
        return {"tag": "v" + str(ctx.params.get("v", 1))}

    async def outline(ctx: Any) -> dict[str, Any]:
        return {"title": "大纲"}

    register("research", research)
    register("outline", outline)
    p = create_project(client)

    jid = client.post(f"/api/projects/{p['id']}/steps/research", json={"v": 1}).json()["job_id"]
    wait_job(client, jid, ("succeeded",))
    jid = client.post(f"/api/projects/{p['id']}/steps/outline", json={}).json()["job_id"]
    wait_job(client, jid, ("succeeded",))
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["research"] == {"tag": "v1"}
    assert detail["outline"] == {"title": "大纲"}
    assert detail["step"] == 2

    # 重做 research → outline 下游产物失效，research 升级到 v2
    jid = client.post(f"/api/projects/{p['id']}/steps/research", json={"v": 2}).json()["job_id"]
    job = wait_job(client, jid, ("succeeded",))
    assert job["result"] == {"artifactVersion": 2}
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["research"] == {"tag": "v2"}
    assert detail["outline"] is None
    assert detail["step"] == 1
    listed = client.get("/api/projects").json()["projects"]
    assert listed[0]["title"] == ""


def test_stale_running_jobs_recovered_on_startup(db_url: str):
    import sqlalchemy as sa
    from sqlalchemy.ext.asyncio import create_async_engine

    async def seed() -> None:
        engine = create_async_engine(db_url)
        async with engine.begin() as conn:
            await conn.execute(
                sa.text(
                    "INSERT INTO projects (id, topic, notes, requirements, created_at, updated_at) "
                    "VALUES ('p1', 't', '', '{}', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
                )
            )
            await conn.execute(
                sa.text(
                    "INSERT INTO jobs (id, project_id, step, status, params, attempts, "
                    "max_attempts, created_at) VALUES "
                    "('jstale', 'p1', 'research', 'running', '{}', 1, 3, '2026-01-01 00:00:00')"
                )
            )
        await engine.dispose()

    from app.db import run_migrations

    run_migrations(db_url)
    asyncio.run(seed())

    app = create_app(db_url=db_url, poll_interval=0.02)
    with TestClient(app) as c:
        job = c.get("/api/jobs/jstale").json()["job"]
        assert job["status"] == "failed"
        assert job["error"] == "服务重启，任务中断"
        events = parse_sse(c.get("/api/jobs/jstale/events").text)
        assert events[-1]["event"] == "error"
        # 阶段 2 起 research 已有 handler，可以手动重试
        res = c.post("/api/jobs/jstale/retry")
        assert res.status_code == 202
        assert res.json()["job"]["step"] == "research"
        assert res.json()["job_id"] != "jstale"
    reset_db()


def test_active_job_endpoint_reports_running_job(client: TestClient, register):
    started = threading.Event()
    release = threading.Event()

    async def handler(ctx: Any) -> dict[str, Any]:
        started.set()
        while not release.is_set():
            await asyncio.sleep(0.01)
        return {"ok": True}

    register("research", handler)
    p = create_project(client)
    url = f"/api/projects/{p['id']}/active-job"
    assert client.get(url).json() == {"job": None}

    res = client.post(f"/api/projects/{p['id']}/steps/research", json={})
    assert res.status_code == 202
    job_id = res.json()["job_id"]
    assert started.wait(2)

    active = client.get(url).json()["job"]
    assert active is not None
    assert active["id"] == job_id
    assert active["step"] == "research"
    assert active["status"] in ("queued", "running")

    release.set()
    wait_job(client, job_id, ("succeeded",))
    assert client.get(url).json() == {"job": None}

    assert client.get("/api/projects/nope/active-job").status_code == 404
