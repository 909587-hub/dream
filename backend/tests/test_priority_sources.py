"""基础信源配置、匹配与选题优先加成。"""

from __future__ import annotations

from typing import Any

import pytest

from app.pipeline import priority_sources as ps
from app.pipeline import topics as topics_pipeline
from app.pipeline.topic_scoring import apply_backend_scoring
from app.services.topic_profile import TopicProfile


def test_priority_config_loads_and_covers_examples() -> None:
    sources = ps.load_priority_sources()
    names = {s["name"] for s in sources}
    assert len(sources) >= 40
    for expected in ("特斯拉", "英伟达", "谷歌", "Meta", "AMD", "DeepSeek", "宇树科技", "长鑫存储"):
        assert expected in names
    kinds = {s["kind"] for s in sources}
    assert {"media", "company", "social"} <= kinds


def test_match_priority_source_by_domain_subdomain_path_and_x_handle() -> None:
    sources = ps.load_priority_sources()
    cases = [
        ("https://blogs.nvidia.com/blog/x", "英伟达"),
        ("https://www.reuters.com/technology/x", "路透社"),
        ("https://x.com/nvidia/status/1", "英伟达"),
        ("https://twitter.com/deepseek_ai/status/2", "DeepSeek"),
        ("https://x.com/elonmusk/status/3", "马斯克"),
        ("https://www.cxmt.com/news", "长鑫存储"),
        ("https://unitree.com/products", "宇树科技"),
    ]
    for url, expected in cases:
        matched = ps.match_priority_source({"url": url}, sources)
        assert matched is not None, url
        assert matched["name"] == expected
    # 普通 X 账号不误匹配具体 handle
    assert ps.match_priority_source({"url": "https://x.com/someone/status/1"}, sources) is None
    assert ps.match_priority_source({"url": "https://example.com/a"}, sources) is None


def test_industry_selection_prefers_relevant_sources() -> None:
    assert "英伟达" in ps.priority_source_names("人工智能", kinds=("company",), limit=5)
    assert "DeepSeek" in ps.priority_source_names("大模型", kinds=("company",), limit=5)
    robotics = ps.priority_source_names("机器人", kinds=("company",), limit=5)
    assert "宇树科技" in robotics
    assert "长鑫存储" in ps.priority_source_names("半导体", kinds=("company",), limit=5)
    assert "马斯克" in ps.priority_source_names("人工智能", kinds=("social",), limit=5)


def test_topic_queries_include_basic_source_hints() -> None:
    official = topics_pipeline._query_official("人工智能", "2026年12月")
    assert "人工智能" in official
    assert "英伟达" in official
    robotics = topics_pipeline._query_official("机器人", "2026年12月")
    assert "宇树科技" in robotics
    chip = topics_pipeline._query_official("半导体", "2026年12月")
    assert "长鑫存储" in chip
    social = topics_pipeline._query_social("人工智能", "2026年12月")
    assert "X" in social and "马斯克" in social


def test_topic_prompt_contains_priority_sources() -> None:
    prompt = topics_pipeline._build_prompt(
        "机器人",
        topics_pipeline.datetime.now().astimezone(),
        TopicProfile(),
        None,
        [{"title": "t", "url": "https://unitree.com/a", "site": "unitree.com", "category": "官方网站", "prioritySource": "宇树科技"}],
        [],
    )
    assert "基础信源" in prompt
    assert "宇树科技" in prompt
    assert "基础信源：宇树科技" in prompt


def test_apply_backend_scoring_adds_priority_bonus() -> None:
    profile = TopicProfile(content_style="干货")
    sources = [
        {"url": "https://blogs.nvidia.com/a", "site": "blogs.nvidia.com"},
        {"url": "https://example.com/b", "site": "example.com"},
    ]
    topics = [
        {
            "title": "英伟达选题",
            "sourceIndexes": [0, 1],
            "scores": {"heat": 7, "relevance": 8, "angleValue": 6},
        },
        {
            "title": "普通选题",
            "sourceIndexes": [1],
            "scores": {"heat": 7, "relevance": 8, "angleValue": 6},
        },
    ]
    out = apply_backend_scoring(topics, profile, [], sources=sources)
    boosted, plain = out
    assert boosted["prioritySources"] == ["英伟达"]
    assert boosted["scores"]["sourceBonus"] == 1.3
    assert boosted["scores"]["total"] == round(0.3 * 7 + 0.4 * 8 + 0.3 * 6 + 1.3, 1)
    assert plain["prioritySources"] == []
    assert plain["scores"]["sourceBonus"] == 0.0
    assert plain["scores"]["total"] == round(0.3 * 7 + 0.4 * 8 + 0.3 * 6, 1)


def test_priority_bonus_caps_at_two() -> None:
    sources = ps.load_priority_sources()
    nvidia = next(s for s in sources if s["name"] == "英伟达")
    tesla = next(s for s in sources if s["name"] == "特斯拉")
    google = next(s for s in sources if s["name"] == "谷歌")
    assert ps.priority_bonus([nvidia, tesla, google]) == 2.0


@pytest.mark.anyio
async def test_run_topic_suggest_prioritizes_basic_sources(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeSearch:
        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []

        async def __call__(self, query: str, *, limit: int = 8, intent: str = "research") -> dict[str, Any]:
            self.calls.append({"query": query, "limit": limit, "intent": intent})
            if intent == "social":
                hits = [{"title": "马斯克谈机器人", "url": "https://x.com/elonmusk/status/1", "snippet": "x", "site": "x.com"}]
            elif "官方博客" in query:
                hits = [{"title": "英伟达发布新芯片", "url": "https://blogs.nvidia.com/blog/new-gpu", "snippet": "y", "site": "blogs.nvidia.com"}]
            else:
                hits = [{"title": "普通新闻", "url": "https://example.com/news", "snippet": "z", "site": "example.com"}]
            return {"hits": hits, "degraded": False}

    fake_search = FakeSearch()

    async def fake_complete_json(*args: Any, **kwargs: Any) -> tuple[Any, None]:
        return (
            {
                "topics": [
                    {
                        "title": "英伟达新芯片选题",
                        "sourceIndexes": [1],
                        "scores": {"heat": 7, "relevance": 8, "angleValue": 6},
                    },
                    {
                        "title": "普通新闻选题",
                        "sourceIndexes": [0],
                        "scores": {"heat": 7, "relevance": 8, "angleValue": 6},
                    },
                ]
            },
            None,
        )

    monkeypatch.setattr(topics_pipeline.search_provider, "search", fake_search)
    monkeypatch.setattr(topics_pipeline.llm_provider, "complete_json", fake_complete_json)
    out = await topics_pipeline.run_topic_suggest("人工智能", profile=TopicProfile(max_topics=5))
    assert len(out["topics"]) == 2
    top = out["topics"][0]
    assert top["title"] == "英伟达新芯片选题"
    assert top["scores"]["sourceBonus"] == 1.3
    assert top["prioritySources"] == ["英伟达"]
    assert out["sources"][1]["prioritySource"] == "英伟达"
    assert out["topics"][1]["prioritySources"] == []
