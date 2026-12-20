"""限流：滑动窗口单元测试 + 步骤任务接口 429。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.services.rate_limit import RateLimiter
from tests.conftest import create_project, wait_job


def test_rate_limiter_sliding_window() -> None:
    now = [100.0]
    limiter = RateLimiter(2, window_s=60.0, clock=lambda: now[0])
    assert limiter.allow("a") is True
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    # 其他 key 不受影响
    assert limiter.allow("b") is True
    # 窗口边缘：还差一点没滑出去，仍拒绝
    now[0] = 150.0
    assert limiter.allow("a") is False
    # 两条命中都滑出 60s 窗口后重新放行两条
    now[0] = 160.5
    assert limiter.allow("a") is True
    assert limiter.allow("a") is True
    assert limiter.allow("a") is False
    # 到 200 时 cutoff=140，160.5 的两条仍在窗口内
    assert limiter.allow("a") is False
    # 到 221 时 cutoff=161，窗口清空
    now[0] = 221.0
    assert limiter.allow("a") is True


def test_rate_limiter_disabled_when_zero() -> None:
    limiter = RateLimiter(0)
    assert limiter.enabled is False
    for _ in range(100):
        assert limiter.allow("a") is True


def test_step_start_is_rate_limited(client: TestClient, app: Any, register: Any) -> None:
    async def fake_research(ctx: Any) -> dict[str, Any]:
        return {"topic": "x", "sources": [], "digest": None, "degraded": False, "note": ""}

    register("research", fake_research)
    app.state.rate_limiter = RateLimiter(2)
    pid = create_project(client)["id"]

    for _ in range(2):
        res = client.post(f"/api/projects/{pid}/steps/research", json={})
        assert res.status_code == 202, res.text
        wait_job(client, res.json()["job_id"], ("succeeded",))

    res = client.post(f"/api/projects/{pid}/steps/research", json={})
    assert res.status_code == 429
    body = res.json()
    assert body["error"]["code"] == "rate_limited"
    assert "频繁" in body["error"]["message"]

    # 其他接口不受限流影响
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/projects").status_code == 200


def test_rate_limiter_can_be_disabled_on_app(client: TestClient, app: Any, register: Any) -> None:
    async def fake_outline(ctx: Any) -> dict[str, Any]:
        return {"title": "T", "sections": []}

    register("outline", fake_outline)
    app.state.rate_limiter = RateLimiter(0)
    pid = create_project(client)["id"]
    for _ in range(3):
        res = client.post(f"/api/projects/{pid}/steps/outline", json={})
        assert res.status_code == 202, res.text
        wait_job(client, res.json()["job_id"], ("succeeded",))
