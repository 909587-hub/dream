"""用量统计：provider 上报、worker 落库、按项目汇总接口。"""

from __future__ import annotations

from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.model_config import ResolvedRole
from app.providers import llm
from app.providers.llm import complete
from app.services import usage as usage_service
from tests.conftest import create_project, wait_job

ARK_BASE = "https://ark.cn-beijing.volces.com/api/v3"


@pytest.fixture(autouse=True)
def fast_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "RETRY_MULTIPLIER", 0.001)


def test_parse_usage_handles_all_protocols() -> None:
    assert usage_service.parse_usage({"prompt_tokens": 12, "completion_tokens": 34}) == (12, 34)
    assert usage_service.parse_usage({"input_tokens": 5, "output_tokens": 7}) == (5, 7)
    assert usage_service.parse_usage({"total_tokens": 99}) == (0, 0)
    assert usage_service.parse_usage(None) == (0, 0)
    assert usage_service.parse_usage({"prompt_tokens": True}) == (0, 0)


def test_record_is_ignored_outside_collector() -> None:
    usage_service.record("writer", "ark", "m", input_tokens=1, output_tokens=2)  # 不抛异常即可


async def test_record_and_collect() -> None:
    with usage_service.collect_usage() as records:
        usage_service.record("writer", "ark", "m", input_tokens=-3, output_tokens=5)
        usage_service.record("outline", "ark", "m2")
    assert records == [
        usage_service.UsageRecord("writer", "ark", "m", 0, 5),
        usage_service.UsageRecord("outline", "ark", "m2", 0, 0),
    ]
    # 上下文退出后不再收集
    usage_service.record("writer", "ark", "m")
    assert len(records) == 2


@respx.mock
async def test_complete_reports_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "test-key")
    respx.post(f"{ARK_BASE}/chat/completions").mock(
        return_value=httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "好"}}],
                "usage": {"prompt_tokens": 11, "completion_tokens": 22},
            },
        )
    )
    with usage_service.collect_usage() as records:
        await complete("writer", prompt="hi")
    assert records == [
        usage_service.UsageRecord("writer", "ark", "doubao-seed-2-1-pro-260915", 11, 22)
    ]


@respx.mock
async def test_responses_and_anthropic_report_usage(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "test-key")
    respx.post(f"{ARK_BASE}/responses").mock(
        return_value=httpx.Response(
            200,
            json={"output_text": "{}", "usage": {"input_tokens": 3, "output_tokens": 4}},
        )
    )
    respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "content": [{"type": "text", "text": "hi"}],
                "usage": {"input_tokens": 8, "output_tokens": 9},
            },
        )
    )
    real_resolve = llm.resolve_role
    anthropic_role = ResolvedRole(
        role_name="outline",
        label="大纲",
        provider_name="anthropic",
        provider_kind="anthropic",
        base_url="https://api.anthropic.com",
        api_key="test-key",
        model="claude-test",
        api="chat",
    )

    def fake_resolve(name: str) -> ResolvedRole:
        return anthropic_role if name == "outline" else real_resolve(name)

    monkeypatch.setattr(llm, "resolve_role", fake_resolve)
    with usage_service.collect_usage() as records:
        await complete("research", prompt="q")
        await complete("outline", prompt="q")
    assert [(r.role, r.provider, r.model, r.input_tokens, r.output_tokens) for r in records] == [
        ("research", "ark", "doubao-seed-2-1-pro-260915", 3, 4),
        ("outline", "anthropic", "claude-test", 8, 9),
    ]


def test_job_usage_is_persisted_and_summarized(client: TestClient, register: Any) -> None:
    async def fake_research(ctx: Any) -> dict[str, Any]:
        usage_service.record("research", "ark", "m-research", input_tokens=100, output_tokens=40)
        usage_service.record("writer", "ark", "m-writer", input_tokens=200, output_tokens=80)
        usage_service.record("writer", "ark", "m-writer", input_tokens=50, output_tokens=10)
        return {"topic": "x", "sources": [], "digest": None, "degraded": False, "note": ""}

    register("research", fake_research)
    pid = create_project(client)["id"]
    job_id = client.post(f"/api/projects/{pid}/steps/research", json={}).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    res = client.get(f"/api/projects/{pid}/usage")
    assert res.status_code == 200
    usage = res.json()["usage"]
    assert usage["calls"] == 3
    assert usage["inputTokens"] == 350
    assert usage["outputTokens"] == 130
    assert usage["costUsd"] == 0.0
    by_role = {item["role"]: item for item in usage["byRole"]}
    assert by_role["writer"] == {
        "role": "writer",
        "provider": "ark",
        "model": "m-writer",
        "calls": 2,
        "inputTokens": 250,
        "outputTokens": 90,
    }
    assert by_role["research"]["calls"] == 1

    # 失败的任务也要把已经花掉的调用记下来
    async def failing_outline(ctx: Any) -> dict[str, Any]:
        usage_service.record("outline", "ark", "m-outline", input_tokens=10, output_tokens=5)
        raise RuntimeError("模型报错")

    register("outline", failing_outline)
    job_id2 = client.post(f"/api/projects/{pid}/steps/outline", json={}).json()["job_id"]
    wait_job(client, job_id2, ("failed",))
    usage2 = client.get(f"/api/projects/{pid}/usage").json()["usage"]
    assert usage2["calls"] == 4
    assert usage2["inputTokens"] == 360

    # 查询别的项目 / 不存在的项目
    other = create_project(client, "另一个")["id"]
    assert client.get(f"/api/projects/{other}/usage").json()["usage"]["calls"] == 0
    assert client.get("/api/projects/nope/usage").status_code == 404
