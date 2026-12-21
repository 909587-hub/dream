from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.db import init_db, reset_db, run_migrations
from app.main import create_app
from app.workers.registry import get_handler, register_handler, unregister_handler


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"


@pytest.fixture
def app(db_url: str):
    return create_app(db_url=db_url, retry_base_delay=0.01, poll_interval=0.02)


@pytest.fixture
def client(app) -> Iterator[TestClient]:
    with TestClient(app) as c:
        yield c
    reset_db()


@pytest.fixture
async def database(db_url: str):
    await asyncio.to_thread(run_migrations, db_url)
    database = init_db(db_url)
    try:
        yield database
    finally:
        await database.dispose()
        reset_db()


@pytest.fixture
def register():
    """临时替换步骤 handler；测试结束后恢复原来的（生产注册的）handler。"""
    previous: dict[str, Any] = {}

    def _register(step: str, handler: Any) -> None:
        if step not in previous:
            previous[step] = get_handler(step)
        register_handler(step, handler)

    yield _register
    for step, old in previous.items():
        if old is None:
            unregister_handler(step)
        else:
            register_handler(step, old)


def parse_sse(text: str) -> list[dict[str, Any]]:
    """把 SSE 响应体解析成 [{id, event, data}]，忽略心跳注释。"""
    events: list[dict[str, Any]] = []
    for block in text.split("\n\n"):
        block = block.strip()
        if not block or block.startswith(":"):
            continue
        ev: dict[str, Any] = {}
        for line in block.splitlines():
            if line.startswith("id: "):
                ev["id"] = int(line[4:])
            elif line.startswith("event: "):
                ev["event"] = line[7:]
            elif line.startswith("data: "):
                ev["data"] = json.loads(line[6:])
        if ev:
            events.append(ev)
    return events


def wait_job(
    client: TestClient, job_id: str, statuses: tuple[str, ...], timeout: float = 5.0
) -> dict[str, Any]:
    deadline = time.time() + timeout
    job: dict[str, Any] = {}
    while time.time() < deadline:
        res = client.get(f"/api/jobs/{job_id}")
        assert res.status_code == 200, res.text
        job = res.json()["job"]
        if job["status"] in statuses:
            return job
        time.sleep(0.02)
    raise AssertionError(f"job {job_id} 未到达状态 {statuses}，最后状态：{job.get('status')}")


def create_project(client: TestClient, topic: str = "测试选题") -> dict[str, Any]:
    res = client.post("/api/projects", json={"topic": topic})
    assert res.status_code == 200, res.text
    return res.json()["project"]
