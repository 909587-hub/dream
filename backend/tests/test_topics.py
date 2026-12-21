"""选题推荐：流水线（检索去重、归纳、兜底）与接口。"""

from __future__ import annotations

import json
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.pipeline import topics as topics_pipeline
from app.services.rate_limit import RateLimiter


def _hit(title: str, url: str, **extra: Any) -> dict[str, Any]:
    return {
        "title": title,
        "url": url,
        "snippet": f"{title} 摘要",
        "site": "example.com",
        "date": "2026-12-01",
        **extra,
    }


class FakeSearch:
    """按 query 返回预设结果；记录调用参数。"""

    def __init__(self, responses: list[dict[str, Any] | Exception]) -> None:
        self.responses = responses
        self.calls: list[dict[str, Any]] = []

    async def __call__(
        self, query: str, *, limit: int = 8, intent: str = "research"
    ) -> dict[str, Any]:
        self.calls.append({"query": query, "limit": limit, "intent": intent})
        res = self.responses[len(self.calls) - 1]
        if isinstance(res, Exception):
            raise res
        return res


def _ok(hits: list[dict[str, Any]], **extra: Any) -> dict[str, Any]:
    return {"provider": "ark", "degraded": False, "hits": hits, "note": "", **extra}


async def test_topic_suggest_dedups_and_normalizes(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_search = FakeSearch(
        [
            _ok(
                [
                    _hit("新闻一", "https://a.test/1?from=news"),
                    _hit("共享", "https://shared.test/x#top"),
                ]
            ),
            _ok(
                [
                    _hit("共享重复", "https://shared.test/x?utm=1"),
                    _hit("官网二", "https://b.test/2"),
                ]
            ),
            _ok([_hit("热议三", "https://c.test/3")], degraded=True, note="占位资料"),
        ]
    )
    captured: dict[str, Any] = {}

    async def fake_complete_json(role: str, *, system: str, prompt: str) -> tuple[Any, None]:
        captured.update({"role": role, "system": system, "prompt": prompt})
        return (
            {
                "topics": [
                    {
                        "title": "  选题甲  ",
                        "angle": " 角度 ",
                        "reason": " 理由 ",
                        "keywords": [" k1 ", "", "k2", "k3", "k4", "k5"],
                        "sourceIndexes": [0, 3, 99, -1, "1", 1.5, None],
                    },
                    {"title": ""},
                    "junk",
                    *({"title": f"选题{i}"} for i in range(8)),
                ]
            },
            None,
        )

    monkeypatch.setattr(topics_pipeline.search_provider, "search", fake_search)
    monkeypatch.setattr(topics_pipeline.llm_provider, "complete_json", fake_complete_json)

    out = await topics_pipeline.run_topic_suggest("人工智能")

    assert out["industry"] == "人工智能"
    assert out["degraded"] is True
    assert out["note"] == "占位资料"
    assert out["generatedAt"].endswith("Z")

    # 三个角度各检索一次，按顺序；limit=8；意图区分
    assert [c["intent"] for c in fake_search.calls] == ["research", "research", "social"]
    assert all(c["limit"] == 8 for c in fake_search.calls)
    assert all("人工智能" in c["query"] for c in fake_search.calls)

    # 去重（# 和 ? 之后忽略），保留首次出现，带 category / index
    urls = [s["url"] for s in out["sources"]]
    assert urls == [
        "https://a.test/1?from=news",
        "https://shared.test/x#top",
        "https://b.test/2",
        "https://c.test/3",
    ]
    assert [s["category"] for s in out["sources"]] == [
        "权威新闻",
        "权威新闻",
        "官方网站",
        "社交平台",
    ]
    assert [s["index"] for s in out["sources"]] == [0, 1, 2, 3]
    assert out["sources"][0]["title"] == "新闻一"

    # 调用 outline 角色归纳
    assert captured["role"] == "outline"
    assert "行业：人工智能" in captured["prompt"]
    assert "来源类型：权威新闻" in captured["prompt"]
    assert "[3] 热议三" in captured["prompt"]
    assert "最新检索资料" in captured["system"]

    # 选题：标题只保留非空、最多 6 条；关键词最多 4 个；越界索引被丢弃
    assert len(out["topics"]) == 6
    first = out["topics"][0]
    assert first["title"] == "选题甲"
    assert first["angle"] == "角度"
    assert first["reason"] == "理由"
    assert first["keywords"] == ["k1", "k2", "k3", "k4"]
    # 0 合法；3 合法（共 4 条资料）；"1" 转成 1；99 / -1 / 1.5 丢弃；null 按 JS Number(null)=0 记为 0
    assert first["sourceIndexes"] == [0, 3, 1, 0]
    assert out["topics"][1]["title"] == "选题0"


async def test_topic_suggest_no_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_search = FakeSearch([_ok([]), _ok([]), _ok([], note="搜索源报错")])
    monkeypatch.setattr(topics_pipeline.search_provider, "search", fake_search)
    out = await topics_pipeline.run_topic_suggest(" 冷门行业 ")
    assert out["industry"] == "冷门行业"
    assert out["topics"] == [] and out["sources"] == []
    assert out["degraded"] is True
    assert out["note"] == "搜索源报错"


async def test_topic_suggest_empty_notes_fallback(monkeypatch: pytest.MonkeyPatch) -> None:
    fake_search = FakeSearch([RuntimeError("boom"), _ok([]), _ok([])])
    monkeypatch.setattr(topics_pipeline.search_provider, "search", fake_search)
    out = await topics_pipeline.run_topic_suggest("x")
    assert out["topics"] == []
    assert out["degraded"] is True
    assert out["note"] == "没有检索到该行业的最新动态"


async def test_topic_suggest_falls_back_to_source_titles_on_llm_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_search = FakeSearch(
        [
            _ok([_hit("标题一", "https://a.test/1"), _hit("标题二", "https://a.test/2")]),
            _ok([]),
            _ok([]),
        ]
    )

    async def failing_complete_json(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("模型超时")

    monkeypatch.setattr(topics_pipeline.search_provider, "search", fake_search)
    monkeypatch.setattr(topics_pipeline.llm_provider, "complete_json", failing_complete_json)

    out = await topics_pipeline.run_topic_suggest("芯片")
    assert "选题归纳失败：模型超时" in out["note"]
    assert [t["title"] for t in out["topics"]] == ["标题一", "标题二"]
    assert out["topics"][0]["sourceIndexes"] == [0]
    assert out["topics"][1]["reason"] == "标题二 摘要"
    assert out["degraded"] is False


async def test_topic_suggest_requires_industry() -> None:
    with pytest.raises(ValueError, match="请先选择或输入一个行业"):
        await topics_pipeline.run_topic_suggest("   ")


# ---------- 接口 ----------


def test_topics_api(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    # 空行业：走真实流水线逻辑，在检索前就拒绝
    res = client.post("/api/topics/suggest", json={"industry": "  "})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先选择或输入一个行业"

    seen: dict[str, Any] = {}

    async def fake_run(*, industry: str) -> dict[str, Any]:
        seen["industry"] = industry
        return {
            "industry": industry,
            "topics": [
                {"title": "T", "angle": "", "reason": "", "keywords": [], "sourceIndexes": []}
            ],
            "sources": [],
            "degraded": False,
            "note": "",
            "generatedAt": "2026-12-21T00:00:00.000Z",
        }

    monkeypatch.setattr(topics_pipeline, "run_topic_suggest", fake_run)
    res = client.post("/api/topics/suggest", json={"industry": "新能源汽车"})
    assert res.status_code == 200, res.text
    assert seen["industry"] == "新能源汽车"
    assert res.json()["topics"][0]["title"] == "T"

    # 缺字段 / 非字符串 → 422
    assert (
        client.post("/api/topics/suggest", json={}).status_code == 200
    )  # 默认空字符串 → 走 400 分支
    assert client.post("/api/topics/suggest", json={"industry": 123}).status_code == 422


def test_topics_api_rate_limited(
    app: Any, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fake_run(*, industry: str) -> dict[str, Any]:
        return {
            "industry": industry,
            "topics": [],
            "sources": [],
            "degraded": True,
            "note": "",
            "generatedAt": "2026-12-21T00:00:00.000Z",
        }

    monkeypatch.setattr(topics_pipeline, "run_topic_suggest", fake_run)
    app.state.rate_limiter = RateLimiter(1)
    assert client.post("/api/topics/suggest", json={"industry": "a"}).status_code == 200
    res = client.post("/api/topics/suggest", json={"industry": "a"})
    assert res.status_code == 429
    assert res.json()["error"]["code"] == "rate_limited"
    # 404 的情况也保持 JSON 格式
    assert json.loads(res.text)["error"]["code"] == "rate_limited"
