from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import socket
import time
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

# app.settings 在导入时会把仓库根目录的 .env 写进 os.environ，所以隔离必须放在导入之后。
from app.db import init_db, reset_db, run_migrations
from app.main import create_app
from app.model_config import get_config
from app.settings import get_settings
from app.workers.registry import get_handler, register_handler, unregister_handler

FIXTURE_CONFIG = Path(__file__).parent / "fixtures" / "models.json"


def _isolate_from_local_environment() -> None:
    """把测试与本机的 .env / config/models.json 解耦。

    用例的断言（provider、模型名、baseUrl、温度、token 上限）都写死成 ark 那套，
    而 config/models.json 是用户随时会改的运行时配置；直接读它会让测试随配置漂移，
    更糟的是本机 .env 里的真实 Key 会让没被 respx 拦住的请求真的发出去（真花钱）。

    Key 不能简单删掉：不少用例（Skill 预览、健康自检）要求角色处于「已就绪」状态。
    这里改成统一替换为假值，真实凭据不会进入测试进程。
    """
    os.environ["CONFIG_PATH"] = str(FIXTURE_CONFIG)
    get_settings.cache_clear()
    get_config.cache_clear()

    for key in [k for k in os.environ if k.endswith(("_API_KEY", "_BASE_URL"))]:
        del os.environ[key]
    for provider in get_config().providers.values():
        if provider.apiKeyEnv:
            os.environ[provider.apiKeyEnv] = f"test-{provider.apiKeyEnv.lower()}"


_isolate_from_local_environment()


def _is_loopback(host: object) -> bool:
    if not isinstance(host, str):
        return False
    if host in ("localhost", ""):
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


@pytest.fixture(autouse=True, scope="session")
def block_outbound_network() -> Iterator[None]:
    """兜底：任何没被 respx 拦住的真实出网请求直接报错，而不是悄悄打到线上。

    respx 在 httpx/httpcore 层拦截，够不到 socket，所以这里放在 socket 层不会误伤 mock。
    """
    real_connect = socket.socket.connect

    def guarded(self: socket.socket, address: Any) -> Any:
        host = address[0] if isinstance(address, tuple) else address
        if not _is_loopback(host):
            raise RuntimeError(
                f"测试尝试真实出网：{address}。请用 respx 拦截该请求，不要直连外部服务。"
            )
        return real_connect(self, address)

    socket.socket.connect = guarded  # type: ignore[method-assign]
    try:
        yield
    finally:
        socket.socket.connect = real_connect  # type: ignore[method-assign]


@pytest.fixture
def db_url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"


@pytest.fixture
def app(db_url: str, tmp_path: Path):
    application = create_app(db_url=db_url, retry_base_delay=0.01, poll_interval=0.02)
    # 选题偏好写到临时目录，不读也不写仓库/本机的 data/topic_profile.json
    application.state.topic_profile_path = tmp_path / "topic_profile.json"
    return application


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
