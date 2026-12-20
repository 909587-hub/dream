"""搜索层测试：mock 兜底、ark 解析、状态记录。"""

from __future__ import annotations

from typing import Any

import pytest

from app.model_config import ResolvedRole
from app.providers import search as search_mod
from app.providers.llm import Completion, LLMError
from app.providers.search import (
    ARK_IMAGE_SYSTEM,
    ARK_SYSTEM,
    MOCK_NOTE,
    reset_search_state,
    search,
    search_status,
)

ARK_HITS = [
    {
        "title": "标题" * 200,
        "url": "https://www.news.example.com/a?x=1",
        "snippet": "摘要" * 300,
        "date": "2026-01-02",
    },
    {"title": "无站点", "url": "https://example.org/b", "snippet": "s", "site": "自定义站"},
    {"title": "非法链接", "url": "ftp://x/y", "snippet": "s"},
    {"title": "不是字典"},
    "not a dict",
]


@pytest.fixture(autouse=True)
def fresh_state() -> None:
    reset_search_state()


def _ark_role(*, tools: list[str] | None = None, api_key: str | None = "k") -> ResolvedRole:
    return ResolvedRole(
        role_name="research",
        label="资料搜集",
        provider_name="ark",
        provider_kind="openai",
        base_url="https://ark.example.com/api/v3",
        api_key=api_key,
        model="m",
        api="responses",
        tools=["web_search"] if tools is None else tools,
    )


async def test_mock_fallback_without_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    res = await search("AI 新闻", limit=3)
    assert res["provider"] == "mock"
    assert res["degraded"] is True
    assert res["note"] == MOCK_NOTE
    assert len(res["hits"]) == 3
    first = res["hits"][0]
    assert first == {
        "title": "[占位] 关于「AI 新闻」的参考资料 1",
        "url": "https://example.com/placeholder/AI%20%E6%96%B0%E9%97%BB/1",
        "snippet": "这是占位摘要，用于在联网搜索未开通时跑通流程。真实运行时此处为「AI 新闻」的检索摘要。",
        "site": "example.com",
        "date": "",
        "placeholder": True,
    }

    status = {s["provider"]: s for s in search_status()}
    assert status["ark"] == {
        "provider": "ark",
        "label": "方舟联网搜索",
        "ready": False,
        "probed": True,
        "reason": "API Key 未配置",
        "degraded": False,
    }
    assert status["mock"]["ready"] is True
    assert status["mock"]["probed"] is True
    assert status["mock"]["degraded"] is True


async def test_mock_caps_at_four(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    res = await search("q", limit=8)
    assert len(res["hits"]) == 4


async def test_ark_success_normalizes_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "k")
    calls: list[dict[str, Any]] = []

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        calls.append({"role": role, **kwargs})
        return Completion(
            text='```json\n{"hits": '
            + __import__("json").dumps([h for h in ARK_HITS if isinstance(h, dict)])
            + "}\n```"
        )

    monkeypatch.setattr(search_mod, "complete", fake_complete)
    res = await search("AI 芯片", limit=5)
    assert res["provider"] == "ark"
    assert res["degraded"] is False
    assert res["note"] == ""
    hits = res["hits"]
    assert [h["url"] for h in hits] == [
        "https://www.news.example.com/a?x=1",
        "https://example.org/b",
    ]
    assert len(hits[0]["title"]) == 200
    assert len(hits[0]["snippet"]) == 400
    assert hits[0]["site"] == "news.example.com"
    assert hits[0]["date"] == "2026-01-02"
    assert hits[1]["site"] == "自定义站"
    assert hits[1]["date"] == ""

    call = calls[0]
    assert call["role"] == "research"
    assert call["system"] == ARK_SYSTEM
    assert call["prompt"] == "检索：AI 芯片\n返回不超过 5 条。"

    status = {s["provider"]: s for s in search_status()}
    assert status["ark"]["ready"] is True
    assert status["ark"]["reason"] == ""
    assert status["ark"]["probed"] is True


async def test_ark_image_intent_uses_image_system(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "k")
    captured: dict[str, Any] = {}

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        captured.update(kwargs)
        return Completion(text='{"hits": []}')

    monkeypatch.setattr(search_mod, "complete", fake_complete)
    res = await search("q", limit=6, intent="image")
    assert captured["system"] == ARK_IMAGE_SYSTEM
    # ark 返回空结果 → 尝试下一个（mock）
    assert res["provider"] == "mock"
    assert res["degraded"] is True


async def test_ark_citations_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "k")

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        return Completion(
            text="不是 JSON",
            citations=[{"url": "https://a.com/x", "title": "标题A"}, {"url": "https://b.com/y"}],
        )

    monkeypatch.setattr(search_mod, "complete", fake_complete)
    res = await search("q", limit=8)
    assert res["provider"] == "ark"
    assert res["hits"][0] == {
        "title": "标题A",
        "url": "https://a.com/x",
        "snippet": "",
        "site": "a.com",
        "date": "",
    }
    assert res["hits"][1]["title"] == "https://b.com/y"


async def test_ark_failure_records_error_and_degrades(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "k")

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        raise LLMError("quota exceeded")

    monkeypatch.setattr(search_mod, "complete", fake_complete)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["ark"]["ready"] is False
    assert status["ark"]["reason"] == "quota exceeded"
    assert status["ark"]["probed"] is True


async def test_ark_requires_web_search_tool(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(search_mod, "resolve_role", lambda name, cfg=None: _ark_role(tools=[]))
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["ark"]["ready"] is False
    assert status["ark"]["reason"] == "未配置 web_search 工具"
    assert status["ark"]["probed"] is True


async def test_no_chain_returns_none(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_search_chain() -> list[str]:
        return ["unknown"]

    cfg = search_mod.get_config()
    monkeypatch.setattr(cfg.search, "chain", ["unknown"])
    res = await search("q", limit=2)
    assert res["provider"] == "none"
    assert res["degraded"] is True
    assert res["hits"] == []
    assert "未知搜索 provider" in res["note"]
