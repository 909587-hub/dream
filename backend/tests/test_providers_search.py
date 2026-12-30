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


# ---------- serper ----------


def _use_serper_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = search_mod.get_config()
    monkeypatch.setattr(cfg.search, "chain", ["serper", "mock"])
    monkeypatch.setitem(
        cfg.search.providers,
        "serper",
        search_mod.SearchProviderConfig(
            label="Serper（Google 搜索）",
            apiKeyEnv="SERPER_API_KEY",
            baseUrl="https://google.serper.dev",
            gl="cn",
            hl="zh-cn",
        ),
    )


async def test_serper_success_normalizes_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_serper_chain(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    calls: list[dict[str, Any]] = []

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append({"url": url, "api_key": api_key, "payload": payload})
        return {
            "organic": [
                {
                    "title": "标题" * 200,
                    "link": "https://www.news.example.com/a?x=1",
                    "snippet": "摘要" * 300,
                    "date": "2026-01-02",
                },
                {"title": "无摘要", "link": "https://example.org/b"},
                {"title": "非法链接", "link": "ftp://x/y"},
                "not a dict",
            ]
        }

    monkeypatch.setattr(search_mod, "_serper_post", fake_post)
    res = await search("AI 芯片", limit=5)
    assert res["provider"] == "serper"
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
    assert hits[1]["snippet"] == "无摘要"
    assert hits[1]["site"] == "example.org"

    call = calls[0]
    assert call["url"] == "https://google.serper.dev/search"
    assert call["api_key"] == "serper-key"
    assert call["payload"] == {"q": "AI 芯片", "num": 5, "gl": "cn", "hl": "zh-cn"}

    status = {s["provider"]: s for s in search_status()}
    assert status["serper"]["ready"] is True
    assert status["serper"]["reason"] == ""
    assert status["serper"]["probed"] is True


async def test_serper_image_intent_uses_images_endpoint(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_serper_chain(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    captured: dict[str, Any] = {}

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        captured.update({"url": url, "payload": payload})
        return {
            "images": [
                {
                    "title": "新闻配图",
                    "link": "https://news.example.com/photo",
                    "source": "新闻站",
                }
            ]
        }

    monkeypatch.setattr(search_mod, "_serper_post", fake_post)
    res = await search("q", limit=6, intent="image")
    assert captured["url"] == "https://google.serper.dev/images"
    assert captured["payload"]["num"] == 6
    assert res["provider"] == "serper"
    assert res["hits"] == [
        {
            "title": "新闻配图",
            "url": "https://news.example.com/photo",
            "snippet": "新闻配图",
            "site": "新闻站",
            "date": "",
        }
    ]


async def test_serper_image_intent_keeps_direct_image_fields(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    _use_serper_chain(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {
            "images": [
                {
                    "title": "芯片特写",
                    "link": "https://news.example.com/report",
                    "source": "新闻站",
                    "imageUrl": "https://cdn.example.com/chip.jpg",
                    "thumbnailUrl": "https://cdn.example.com/chip-thumb.jpg",
                    "imageWidth": 1600,
                    "imageHeight": 900,
                },
                {
                    "title": "坏图",
                    "link": "https://news.example.com/bad",
                    "imageUrl": "javascript:void(0)",
                    "imageWidth": 0,
                    "imageHeight": "900",
                },
            ]
        }

    monkeypatch.setattr(search_mod, "_serper_post", fake_post)
    res = await search("芯片 特写", limit=6, intent="image")
    assert res["hits"][0] == {
        "title": "芯片特写",
        "url": "https://news.example.com/report",
        "snippet": "芯片特写",
        "site": "新闻站",
        "date": "",
        "imageUrl": "https://cdn.example.com/chip.jpg",
        "thumbnailUrl": "https://cdn.example.com/chip-thumb.jpg",
        "width": 1600,
        "height": 900,
    }
    assert res["hits"][1] == {
        "title": "坏图",
        "url": "https://news.example.com/bad",
        "snippet": "坏图",
        "site": "news.example.com",
        "date": "",
    }


async def test_parallel_image_hits_dedupe_by_image_url(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_parallel_serper_bailian(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    monkeypatch.setenv("PROVIDER_BAILIAN_API_KEY", "bl-key")

    async def fake_serper_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        assert url == "https://google.serper.dev/images"
        return {
            "images": [
                {
                    "title": "图1",
                    "link": "https://a.com/page",
                    "imageUrl": "https://cdn.a.com/1.jpg",
                },
                {
                    "title": "图2",
                    "link": "https://a.com/page",
                    "imageUrl": "https://cdn.a.com/2.jpg",
                },
            ]
        }

    async def fake_bailian_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        return _mcp_call_response([{"title": "同页", "url": "https://a.com/page"}])

    monkeypatch.setattr(search_mod, "_serper_post", fake_serper_post)
    monkeypatch.setattr(search_mod, "_bailian_post", fake_bailian_post)
    res = await search("图", limit=5, intent="image")
    # 同一结果页的两张不同原图不会因 url 相同被误合并；仅网页地址的结果单独保留作兜底
    assert [h.get("imageUrl") for h in res["hits"]] == [
        "https://cdn.a.com/1.jpg",
        "https://cdn.a.com/2.jpg",
        None,
    ]
    assert res["hits"][2]["url"] == "https://a.com/page"


async def test_serper_missing_key_falls_back_and_reports_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_serper_chain(monkeypatch)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["serper"] == {
        "provider": "serper",
        "label": "Serper（Google 搜索）",
        "ready": False,
        "probed": True,
        "reason": "API Key 未配置",
        "degraded": False,
    }


async def test_serper_failure_records_error_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_serper_chain(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("serper 请求失败：403 Forbidden")

    monkeypatch.setattr(search_mod, "_serper_post", fake_post)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["serper"]["ready"] is False
    assert status["serper"]["reason"] == "serper 请求失败：403 Forbidden"
    assert status["serper"]["probed"] is True


def _use_bailian_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = search_mod.get_config()
    monkeypatch.setattr(cfg.search, "chain", ["bailian", "mock"])
    monkeypatch.setitem(
        cfg.search.providers,
        "bailian",
        search_mod.SearchProviderConfig(
            label="阿里百炼联网搜索增强版（MCP）",
            apiKeyEnv="PROVIDER_BAILIAN_API_KEY",
            baseUrl="https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp",
            tool="bailian_web_search",
        ),
    )


def _mcp_call_response(pages: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "jsonrpc": "2.0",
        "id": 1,
        "result": {
            "content": [{"type": "text", "text": __import__("json").dumps({"pages": pages}, ensure_ascii=False)}]
        },
    }


async def test_bailian_success_normalizes_hits(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_bailian_chain(monkeypatch)
    monkeypatch.setenv("PROVIDER_BAILIAN_API_KEY", "bl-key")
    calls: list[dict[str, Any]] = []

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append({"url": url, "api_key": api_key, "payload": payload})
        return _mcp_call_response(
            [
                {
                    "title": "标题" * 200,
                    "url": "https://www.news.example.com/a?x=1",
                    "snippet": "摘要" * 300,
                    "hostname": "新浪网",
                },
                {"title": "无摘要", "url": "https://example.org/b"},
                {"title": "非法链接", "url": "ftp://x/y"},
                "not a dict",
            ]
        )

    monkeypatch.setattr(search_mod, "_bailian_post", fake_post)
    res = await search("AI 芯片", limit=5)
    assert res["provider"] == "bailian"
    assert res["degraded"] is False
    hits = res["hits"]
    assert [h["url"] for h in hits] == [
        "https://www.news.example.com/a?x=1",
        "https://example.org/b",
    ]
    assert len(hits[0]["title"]) == 200
    assert len(hits[0]["snippet"]) == 400
    assert hits[0]["site"] == "新浪网"
    assert hits[0]["date"] == ""
    assert hits[1]["snippet"] == "无摘要"
    assert hits[1]["site"] == "example.org"

    call = calls[0]
    assert call["url"] == "https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp"
    assert call["api_key"] == "bl-key"
    assert call["payload"] == {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": "bailian_web_search", "arguments": {"query": "AI 芯片", "count": 5}},
    }

    status = {s["provider"]: s for s in search_status()}
    assert status["bailian"]["ready"] is True
    assert status["bailian"]["reason"] == ""
    assert status["bailian"]["probed"] is True


async def test_bailian_image_intent_boosts_query(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_bailian_chain(monkeypatch)
    monkeypatch.setenv("PROVIDER_BAILIAN_API_KEY", "bl-key")
    captured: dict[str, Any] = {}

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        captured.update(payload)
        return _mcp_call_response([{"title": "图", "url": "https://example.com/p", "snippet": "s"}])

    monkeypatch.setattr(search_mod, "_bailian_post", fake_post)
    res = await search("火箭发射", limit=3, intent="image")
    assert captured["params"]["arguments"] == {"query": "火箭发射 图片", "count": 3}
    assert res["provider"] == "bailian"


async def test_bailian_missing_key_falls_back_and_reports_status(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_bailian_chain(monkeypatch)
    monkeypatch.delenv("PROVIDER_BAILIAN_API_KEY", raising=False)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["bailian"] == {
        "provider": "bailian",
        "label": "阿里百炼联网搜索增强版（MCP）",
        "ready": False,
        "probed": True,
        "reason": "API Key 未配置",
        "degraded": False,
    }


async def test_bailian_failure_records_error_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_bailian_chain(monkeypatch)
    monkeypatch.setenv("PROVIDER_BAILIAN_API_KEY", "bl-key")

    async def fake_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        raise RuntimeError("bailian 请求失败：401 Unauthorized")

    monkeypatch.setattr(search_mod, "_bailian_post", fake_post)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    status = {s["provider"]: s for s in search_status()}
    assert status["bailian"]["ready"] is False
    assert status["bailian"]["reason"] == "bailian 请求失败：401 Unauthorized"
    assert status["bailian"]["probed"] is True


def test_bailian_sse_response_parsing() -> None:
    import httpx

    resp = httpx.Response(
        200,
        headers={"content-type": "text/event-stream"},
        text='event: message\ndata: {"jsonrpc":"2.0","id":1,"result":{"content":[{"type":"text","text":"{}"}]}}\n\n',
    )
    parsed = search_mod._parse_mcp_payload(resp)
    assert parsed["result"]["content"][0]["text"] == "{}"


# ---------- parallel merge ----------


def _use_parallel_serper_bailian(monkeypatch: pytest.MonkeyPatch) -> None:
    cfg = search_mod.get_config()
    monkeypatch.setattr(cfg.search, "chain", ["serper", "bailian", "ark", "mock"])
    monkeypatch.setattr(cfg.search, "parallel", ["serper", "bailian"])
    monkeypatch.setitem(
        cfg.search.providers,
        "serper",
        search_mod.SearchProviderConfig(
            label="Serper（Google 搜索）",
            apiKeyEnv="SERPER_API_KEY",
            baseUrl="https://google.serper.dev",
            gl="cn",
            hl="zh-cn",
        ),
    )
    monkeypatch.setitem(
        cfg.search.providers,
        "bailian",
        search_mod.SearchProviderConfig(
            label="阿里百炼联网搜索增强版（MCP）",
            apiKeyEnv="PROVIDER_BAILIAN_API_KEY",
            baseUrl="https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp",
            tool="bailian_web_search",
        ),
    )


async def test_parallel_merges_and_dedupes_serper_bailian(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_parallel_serper_bailian(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    monkeypatch.setenv("PROVIDER_BAILIAN_API_KEY", "bl-key")
    called: list[str] = []

    async def fake_serper_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        called.append("serper")
        return {
            "organic": [
                {"title": "A", "link": "https://www.a.com/x/?utm_source=s", "snippet": "sa"},
                {"title": "B", "link": "https://b.com/y", "snippet": "sb"},
            ]
        }

    async def fake_bailian_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        called.append("bailian")
        return _mcp_call_response(
            [
                {"title": "A dup", "url": "https://a.com/x", "snippet": "dup"},
                {"title": "C", "url": "https://c.com/z", "snippet": "sc"},
            ]
        )

    monkeypatch.setattr(search_mod, "_serper_post", fake_serper_post)
    monkeypatch.setattr(search_mod, "_bailian_post", fake_bailian_post)
    res = await search("AI 芯片", limit=5)
    assert sorted(called) == ["bailian", "serper"]
    assert res["provider"] == "serper+bailian"
    assert res["degraded"] is False
    assert [h["url"] for h in res["hits"]] == [
        "https://www.a.com/x/?utm_source=s",
        "https://b.com/y",
        "https://c.com/z",
    ]


async def test_parallel_partial_failure_keeps_other_provider(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_parallel_serper_bailian(monkeypatch)
    monkeypatch.setenv("SERPER_API_KEY", "serper-key")
    monkeypatch.delenv("PROVIDER_BAILIAN_API_KEY", raising=False)

    async def fake_serper_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
        return {"organic": [{"title": "A", "link": "https://a.com/x", "snippet": "sa"}]}

    monkeypatch.setattr(search_mod, "_serper_post", fake_serper_post)
    res = await search("q", limit=3)
    assert res["provider"] == "serper"
    assert res["degraded"] is False
    assert [h["url"] for h in res["hits"]] == ["https://a.com/x"]
    status = {s["provider"]: s for s in search_status()}
    assert status["bailian"]["ready"] is False
    assert status["bailian"]["reason"] == "API Key 未配置"


async def test_parallel_all_failed_falls_back_to_chain(monkeypatch: pytest.MonkeyPatch) -> None:
    _use_parallel_serper_bailian(monkeypatch)
    monkeypatch.delenv("SERPER_API_KEY", raising=False)
    monkeypatch.delenv("PROVIDER_BAILIAN_API_KEY", raising=False)
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    res = await search("q", limit=2)
    assert res["provider"] == "mock"
    assert res["degraded"] is True
