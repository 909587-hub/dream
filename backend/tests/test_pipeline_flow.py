"""流水线各步骤流程测试（monkeypatch 掉 provider，不触网）。"""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.pipeline import content as content_mod
from app.pipeline import cover as cover_mod
from app.pipeline import illustrate as illustrate_mod
from app.pipeline import outline as outline_mod
from app.pipeline import research as research_mod
from app.pipeline.illustrate import hash_id
from app.providers.llm import Completion, LLMError

# ---------- 第 1 步：资料 ----------


async def test_run_research_angles_search_dedupe_and_digest(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: dict[str, list[Any]] = {"angles": [], "digest": [], "search": []}

    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        if "互补检索词" in (kwargs.get("system") or ""):
            calls["angles"].append(kwargs["prompt"])
            return {"angles": ["AI 芯片 进展", "  ", 123, "AI 芯片 影响"]}, Completion(text="")
        calls["digest"].append(kwargs["prompt"])
        return (
            {
                "summary": "概述",
                "angles": ["角度1"],
                "facts": [
                    {"point": "事实1", "sourceIndex": 0},
                    {"point": ""},
                    {"sourceIndex": 1},
                    None,
                ],
                "quotes": [{"text": "话1", "speaker": "人"}, {"text": ""}, "bad"],
                "gaps": ["缺数据"],
            },
            Completion(text=""),
        )

    async def fake_search(query: str, *, limit: int = 8, intent: str = "research") -> dict:
        calls["search"].append((query, limit, intent))
        if query == "AI 芯片 进展":
            return {
                "provider": "ark",
                "degraded": False,
                "note": "",
                "hits": [
                    {
                        "title": "T1",
                        "url": "https://a.com/1?x=1",
                        "snippet": "s1",
                        "site": "a.com",
                        "date": "2026-01-01",
                    },
                    {
                        "title": "T2",
                        "url": "https://a.com/1#frag",
                        "snippet": "dup",
                        "site": "a.com",
                        "date": "",
                    },
                ],
            }
        return {
            "provider": "mock",
            "degraded": True,
            "note": "占位说明",
            "hits": [
                {
                    "title": "T3",
                    "url": "https://a.com/1",
                    "snippet": "dup-by-query",
                    "site": "a.com",
                    "date": "",
                },
                {
                    "title": "T4",
                    "url": "https://b.com/2",
                    "snippet": "s2",
                    "site": "b.com",
                    "date": "",
                },
            ],
        }

    monkeypatch.setattr(research_mod, "complete_json", fake_complete_json)
    monkeypatch.setattr(research_mod, "search", fake_search)

    async def fake_extract_images(url: str, limit: int = 4) -> list[dict[str, Any]]:
        return [
            {
                "imageUrl": f"{url}/img.jpg",
                "pageUrl": url,
                "pageTitle": "T",
                "caption": "现场图",
            }
        ]

    async def fake_probe_image(url: str, min_width: int = 480) -> dict[str, Any]:
        return {"ok": True, "width": 1200, "height": 800, "bytes": 1000}

    monkeypatch.setattr(research_mod, "extract_images", fake_extract_images)
    monkeypatch.setattr(research_mod, "probe_image", fake_probe_image)

    events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        events.append(payload)

    res = await research_mod.run_research("AI 芯片", notes="偏技术", on_progress=on_progress)

    assert res["topic"] == "AI 芯片"
    assert res["angles"] == ["AI 芯片 进展", "AI 芯片 影响"]
    assert res["degraded"] is True
    assert res["note"] == "占位说明"
    assert [s["url"] for s in res["sources"]] == ["https://a.com/1?x=1", "https://b.com/2"]
    assert res["sources"][0]["angle"] == "AI 芯片 进展"
    assert res["sources"][0]["index"] == 0
    assert res["sources"][1]["angle"] == "AI 芯片 影响"
    assert res["sources"][1]["index"] == 1
    assert res["digest"] == {
        "summary": "概述",
        "angles": ["角度1"],
        "facts": [{"point": "事实1", "sourceIndex": 0}],
        "quotes": [{"text": "话1", "speaker": "人"}],
        "gaps": ["缺数据"],
    }
    assert [im["imageUrl"] for im in res["images"]] == [
        "https://a.com/1?x=1/img.jpg",
        "https://b.com/2/img.jpg",
    ]
    assert res["images"][0]["kind"] == "original"
    assert res["images"][0]["width"] == 1200
    assert res["images"][0]["credit"]["text"].startswith("图片来源：a.com")

    assert calls["angles"][0] == "选题：AI 芯片\n补充要求：偏技术"
    digest_prompt = calls["digest"][0]
    assert digest_prompt.startswith("选题：AI 芯片\n补充要求：偏技术\n\n检索结果：\n")
    assert "[0] T1" in digest_prompt
    assert "    站点：a.com | 2026-01-01" in digest_prompt
    assert "[1] T4" in digest_prompt
    assert set(calls["search"]) == {
        ("AI 芯片 进展", 8, "research"),
        ("AI 芯片 影响", 8, "research"),
    }
    assert [e["stage"] for e in events] == ["angles", "search", "digest"]
    assert events[1]["angles"] == ["AI 芯片 进展", "AI 芯片 影响"]


async def test_sector_brief_separates_hook(monkeypatch: pytest.MonkeyPatch) -> None:
    async def model(role: str, **kwargs: Any) -> tuple:
        assert "Claude Code" not in kwargs["prompt"]
        assert "AI行业整体" in kwargs["prompt"]
        return dict.fromkeys(research_mod.BRIEF_FIELDS, "行业变化"), None

    monkeypatch.setattr(research_mod, "complete_json", model)
    plan = await research_mod.preview_brief("Claude Code", "根据选题分析当前AI行业的现状")
    assert "Claude Code" in plan["hook"]


async def test_run_research_fallback_angles_and_no_sources(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def bad_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        raise LLMError("no key")

    async def no_hits(query: str, **kwargs: Any) -> dict:
        raise RuntimeError("search down")

    monkeypatch.setattr(research_mod, "complete_json", bad_json)
    monkeypatch.setattr(research_mod, "search", no_hits)

    res = await research_mod.run_research("主题")
    assert res["angles"] == ["主题", "主题 最新进展", "主题 影响 分析"]
    assert res["sources"] == []
    assert res["images"] == []
    assert res["digest"] is None
    assert res["degraded"] is True
    assert res["note"] == "所有检索角度均未返回结果"


async def test_run_research_digest_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        if "互补检索词" in (kwargs.get("system") or ""):
            return {"angles": ["q1"]}, Completion(text="")
        raise RuntimeError("boom")

    async def fake_search(query: str, **kwargs: Any) -> dict:
        return {
            "provider": "ark",
            "degraded": False,
            "note": "",
            "hits": [{"title": "T", "url": "https://a/1", "snippet": "s", "site": "a", "date": ""}],
        }

    monkeypatch.setattr(research_mod, "complete_json", fake_complete_json)
    monkeypatch.setattr(research_mod, "search", fake_search)

    async def no_images(url: str, limit: int = 4) -> list[dict[str, Any]]:
        return []

    monkeypatch.setattr(research_mod, "extract_images", no_images)

    res = await research_mod.run_research("主题")
    assert res["degraded"] is False
    assert res["images"] == []
    assert res["digest"] == {
        "summary": "",
        "angles": [],
        "facts": [],
        "quotes": [],
        "gaps": ["资料归纳失败：boom"],
    }


# ---------- 第 2 步：大纲 ----------


async def test_run_outline_prompt_and_fallbacks(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        captured.update(kwargs)
        captured["role"] = role
        return (
            {
                "title": "",
                "sections": [
                    {
                        "heading": "第一节",
                        "points": ["p1"],
                        "sourceIndexes": [0],
                        "wordBudget": 0,
                    },
                    {"summary": "只有摘要"},
                    {},
                ],
            },
            Completion(text=""),
        )

    monkeypatch.setattr(outline_mod, "complete_json", fake_complete_json)

    research = {
        "digest": {
            "summary": "概述",
            "facts": [{"point": "事实", "sourceIndex": 0}, {"point": "事实2"}],
            "quotes": [{"speaker": "", "text": "引述"}],
            "gaps": ["缺口1", "缺口2"],
        },
        "sources": [{"title": "来源A", "site": "a.com"}],
    }
    res = await outline_mod.run_outline(
        "主题", research, {"words": 2000, "style": "轻松", "extra": "多一点数据"}
    )

    assert captured["role"] == "outline"
    assert captured["system"] == outline_mod.SYSTEM
    prompt = captured["prompt"]
    assert prompt.startswith(
        "选题：主题\n目标字数：约 2000 字\n语言风格：轻松\n额外要求：多一点数据\n\n"
    )
    assert "资料概述：概述" in prompt
    assert "  - 事实（来源 [0]）" in prompt
    assert "  - 事实2（来源 [?]）" in prompt
    assert "  - 佚名：「引述」" in prompt
    assert "  [0] 来源A — a.com" in prompt
    assert "资料缺口" not in prompt and "缺口1" not in prompt

    assert res["title"] == "主题"
    assert res["tone"] == "轻松"
    assert res["targetWords"] == 2000
    assert res["sections"][0] == {
        "id": "s1",
        "heading": "第一节",
        "summary": "",
        "points": ["p1"],
        "sourceIndexes": [0],
        "imageHint": "",
        "wordBudget": 667,
    }
    assert res["sections"][1]["heading"] == "第 2 节"
    assert res["sections"][2]["heading"] == "第 3 节"
    assert all(s["wordBudget"] == 667 for s in res["sections"])


async def test_run_outline_without_research_or_requirements(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured: dict[str, Any] = {}

    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        captured.update(kwargs)
        return {}, Completion(text="")

    monkeypatch.setattr(outline_mod, "complete_json", fake_complete_json)
    res = await outline_mod.run_outline("主题")
    assert captured["prompt"] == (
        "选题：主题\n目标字数：约 2000 字\n语言风格：专业、克制、有信息密度\n\n"
        "（暂无资料，请基于选题本身给出合理大纲）"
    )
    assert res["sections"] == []
    assert res["title"] == "主题"
    assert res["tone"] == "专业、克制、有信息密度"


# ---------- 第 3 步：正文 ----------


async def test_outline_uses_brief_not_audit_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def model(role: str, **kwargs: Any) -> tuple:
        prompt = kwargs["prompt"]
        assert "AI行业变化" in prompt and "[1] 案例" in prompt
        assert "资料概述：行业概览" in prompt
        assert "关键事实：" in prompt and "  - 数据：营收增长 30%（来源 [1]）" in prompt
        assert "可用引述：" in prompt and "  - 张总：「增长仍在继续」" in prompt
        assert "待核查笔记" not in prompt and "占位页" not in prompt
        return {"sections": [{"heading": "效率变化"}]}, None

    monkeypatch.setattr(outline_mod, "complete_json", model)
    await outline_mod.run_outline(
        "大睡理论",
        {
            "brief": {"theme": "AI行业变化"},
            "digest": {
                "summary": "行业概览",
                "facts": [{"kind": "数据：", "point": "营收增长 30%", "sourceIndex": 1}],
                "quotes": [{"speaker": "张总", "text": "增长仍在继续", "sourceIndex": 1}],
                "gaps": ["待核查笔记"],
            },
            "sources": [{"title": "占位页", "placeholder": True}, {"title": "案例"}],
        },
    )


async def test_run_content_generates_once_without_review_or_revision(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    roles: list[str] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        roles.append(role)
        assert "AI行业变化" in kwargs["prompt"]
        return {"intro": "引", "sections": [{"id": "custom", "body": "正文" * 20}]}, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    article = await content_mod.run_content(
        {"title": "大睡理论", "targetWords": 100, "sections": [{"id": "custom", "heading": "题"}]},
        {"brief": {"theme": "AI行业变化"}},
    )
    assert roles == ["writer"]
    assert article["sections"][0]["id"] == "custom"
    assert "editorial" not in article


async def test_run_content_per_section_prompts_and_cleaning(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []
    replies = [
        "```markdown\n## 第一节 标题\n\n第一段内容 [1]。\n```",
        "# 第二节 标题\n\n第二段内容。",
        "## 前言\n\n开场。",
    ]

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        seen.append({"role": role, **kwargs})
        return Completion(text=replies[len(seen) - 1])

    monkeypatch.setattr(content_mod, "complete", fake_complete)

    outline = {
        "title": "文章标题",
        "subtitle": "导语",
        "angle": "角度",
        "audience": "读者",
        "tone": "风格",
        "sections": [
            {
                "id": "s1",
                "heading": "第一节 标题",
                "summary": "摘要1",
                "points": ["要点1"],
                "sourceIndexes": [1],
                "imageHint": "图1",
                "wordBudget": 300,
            },
            {
                "id": "s2",
                "heading": "第二节 标题",
                "summary": "",
                "points": [],
                "sourceIndexes": [],
                "imageHint": "图2",
                "wordBudget": 500,
            },
        ],
    }
    research = {
        "sources": [
            {"title": "源0", "site": "s0", "snippet": "摘0"},
            {"title": "源1", "site": "s1", "snippet": "摘1"},
        ],
        "digest": {
            "facts": [
                {"point": "事实1", "sourceIndex": 1},
                {"point": "事实2", "sourceIndex": 0},
            ],
            "quotes": [
                {"speaker": "专家", "text": "引述1", "sourceIndex": 1},
                {"speaker": "", "text": "引述2", "sourceIndex": 0},
            ],
        },
    }
    events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        events.append(payload)

    res = await content_mod._draft_sections(outline, research, on_progress=on_progress)

    assert [s["role"] for s in seen] == ["writer", "writer", "writer"]
    assert "第二段内容。" in seen[2]["prompt"]
    assert seen[0]["system"] == content_mod.SYSTEM
    p1 = seen[0]["prompt"]
    assert p1.startswith(
        "文章标题：文章标题\n导语：导语\n核心角度：角度\n目标读者：读者\n语言风格：风格\n\n"
        "全文大纲：\n1. 第一节 标题 —— 摘要1\n2. 第二节 标题\n\n────────────────\n"
        "现在写第 1 节：第一节 标题\n前言另写，第一节直接展开实质内容，不要再写导语。\n"
    )
    assert "写作线索（融入行文，不逐条解说）：\n- 要点1\n建议字数：300 字左右\n" in p1
    assert "参考素材：\n[1] 源1（s1）\n     摘1\n" in p1
    assert "素材要点（按需取用；引用具体数据或原话时带 [n] 标注）：\n- 事实1 [1]" in p1
    assert "事实2" not in p1
    assert "可用引述：\n- 专家：「引述1」" in p1
    assert "上一节的结尾" not in p1

    p2 = seen[1]["prompt"]
    assert "现在写第 2 节：第二节 标题\n这是文章的收尾章节" in p2
    assert "已写正文" in p2 and "回到全文主线：角度" in p2
    assert "全文主线：角度" in seen[2]["prompt"]
    assert "参考素材：\n[0] 源0（s0）\n     摘0\n[1] 源1（s1）\n     摘1\n" in p2
    assert "- 事实1 [1]\n- 事实2 [0]" in p2
    assert "可用引述" not in p2
    assert (
        "上一节的结尾是：「...## 第一节 标题 第一段内容 [1]。」，请自然承接，不要重复其措辞。" in p2
    )

    assert res["title"] == "文章标题"
    assert res["subtitle"] == "导语"
    sec1, sec2 = res["sections"]
    assert sec1 == {
        "id": "s1",
        "heading": "第一节 标题",
        "markdown": "## 第一节 标题\n\n第一段内容 [1]。",
        "words": 10,
        "imageHint": "图1",
        "sourceIndexes": [1],
    }
    assert sec2["markdown"] == "## 第二节 标题\n\n第二段内容。"
    assert sec2["words"] == 10
    assert res["intro"] == "开场。"
    assert res["markdown"] == "开场。\n\n" + sec1["markdown"] + "\n\n" + sec2["markdown"]
    assert res["words"] == 22
    assert events == [
        {
            "stage": "section",
            "index": 0,
            "total": 2,
            "message": "正在撰写第 1/2 节：第一节 标题",
        },
        {
            "stage": "section",
            "index": 1,
            "total": 2,
            "message": "正在撰写第 2/2 节：第二节 标题",
        },
        {"stage": "intro", "message": "正在根据全文撰写前言"},
    ]


async def test_run_content_without_research(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        seen.append(kwargs["prompt"])
        return Completion(text="正文")

    monkeypatch.setattr(content_mod, "complete", fake_complete)
    res = await content_mod._draft_sections(
        {"title": "T", "sections": [{"id": "s1", "heading": "H", "wordBudget": 100}]}
    )
    assert "不以通识介绍填充篇幅" in seen[0]
    assert "核心角度：（未指定）" in seen[0]
    assert "目标读者：公众号读者" in seen[0]
    assert "语言风格：专业、克制" in seen[0]
    assert res["sections"][0]["markdown"] == "## H\n\n正文"


def test_prompts_are_wechat_article_oriented() -> None:
    assert "公众号" in research_mod.BRIEF_SYSTEM
    assert "求证" in research_mod.BRIEF_SYSTEM
    assert "公众号" in outline_mod.SYSTEM
    assert "公众号" in content_mod.FULL_SYSTEM
    assert "分析、判断和过渡不必标注" in content_mod.SYSTEM
    assert "必须依据给定资料，并在句末用 [n] 标注" not in content_mod.SYSTEM
    assert not hasattr(content_mod, "CHECK_SYSTEM")


# ---------- 第 4 步：配图 ----------


async def test_collect_from_pages_scores_filters_and_maps(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    extracted: list[tuple[str, int]] = []

    async def fake_extract(url: str, *, limit: int = 8) -> list[dict[str, Any]]:
        extracted.append((url, limit))
        if url == "https://www.gov.cn/news/1.html":
            return [
                {
                    "imageUrl": "https://img.gov.cn/hero.jpg",
                    "pageUrl": url,
                    "pageTitle": "关于人工智能的报道",
                    "siteName": "中国政府网",
                    "caption": "这是一张很长的图注说明文字",
                    "score": 100,
                },
                {
                    "imageUrl": "https://img.gov.cn/dead.jpg",
                    "pageUrl": url,
                    "pageTitle": "t",
                    "siteName": "s",
                    "caption": "",
                    "score": 80,
                },
            ]
        return [
            {
                "imageUrl": "https://img.example.com/small.jpg",
                "pageUrl": url,
                "pageTitle": "其他",
                "siteName": "",
                "caption": "",
                "score": 40,
            }
        ]

    probed: list[tuple[str, int]] = []

    async def fake_probe(url: str, *, min_width: int = 600) -> dict[str, Any]:
        probed.append((url, min_width))
        if "dead" in url:
            return {"ok": False, "reason": "dead"}
        return {
            "ok": True,
            "bytes": 123456,
            "contentType": "image/jpeg",
            "width": 1600,
            "height": 900,
        }

    monkeypatch.setattr(illustrate_mod, "extract_images", fake_extract)
    monkeypatch.setattr(illustrate_mod, "probe_image", fake_probe)

    pages = [
        {"url": "https://www.gov.cn/news/1.html", "snippet": "snip", "date": "2026-01-01"},
        {"url": "https://example.com/page", "snippet": "", "date": ""},
    ]
    got = await illustrate_mod.collect_from_pages(
        pages, {"heading": "人工智能 进展", "imageHint": ""}
    )

    assert extracted == [
        ("https://www.gov.cn/news/1.html", 4),
        ("https://example.com/page", 4),
    ]
    assert probed == [
        ("https://img.gov.cn/hero.jpg", 480),
        ("https://img.gov.cn/dead.jpg", 480),
        ("https://img.example.com/small.jpg", 480),
    ]
    assert [c["imageUrl"] for c in got] == [
        "https://img.gov.cn/hero.jpg",
        "https://img.example.com/small.jpg",
    ]
    hero, small = got
    assert hero == {
        "pageDate": "2026-01-01",
        "id": hash_id("https://img.gov.cn/hero.jpg"),
        "kind": "original",
        "imageUrl": "https://img.gov.cn/hero.jpg",
        "pageUrl": "https://www.gov.cn/news/1.html",
        "pageTitle": "关于人工智能的报道",
        "caption": "这是一张很长的图注说明文字",
        "siteName": "中国政府网",
        "width": 1600,
        "height": 900,
        "bytes": 123456,
        # 100 + 60(信任域名，www.gov.cn→gov.cn 不吃 gov 正则) + 25 + 30 + 15 + 10(人工智能)
        "score": 240,
        "credit": {
            "text": "图片来源：中国政府网 —《关于人工智能的报道》",
            "url": "https://www.gov.cn/news/1.html",
        },
    }
    assert small["siteName"] == "example.com"
    assert small["caption"] == "其他"
    assert small["score"] == 85


async def test_collect_from_pages_limits_probes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_extract(url: str, *, limit: int = 8) -> list[dict[str, Any]]:
        return [
            {
                "imageUrl": f"https://img.example.com/{i}.jpg",
                "pageUrl": url,
                "pageTitle": "t",
                "siteName": "s",
                "caption": "",
                "score": 40,
            }
            for i in range(20)
        ]

    probed: list[str] = []

    async def fake_probe(url: str, *, min_width: int = 600) -> dict[str, Any]:
        probed.append(url)
        return {"ok": False, "reason": "x"}

    monkeypatch.setattr(illustrate_mod, "extract_images", fake_extract)
    monkeypatch.setattr(illustrate_mod, "probe_image", fake_probe)

    got = await illustrate_mod.collect_from_pages(
        [{"url": f"https://example.com/p{i}", "snippet": "", "date": ""} for i in range(8)],
        {"heading": "H", "imageHint": ""},
    )
    assert got == []
    assert len(probed) == 18  # 每节候选 6 张 × 3
    assert probed[0] == "https://img.example.com/0.jpg"


async def test_run_illustrate_falls_back_to_generated(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def fake_search(query: str, *, limit: int = 6, intent: str = "image") -> dict:
        captured["search"] = (query, limit, intent)
        return {
            "provider": "mock",
            "degraded": True,
            "note": "占位",
            "hits": [
                {
                    "title": "p",
                    "url": "https://example.com/placeholder/x/1",
                    "snippet": "",
                    "site": "",
                    "date": "",
                    "placeholder": True,
                }
            ],
        }

    async def fake_generate(
        *, prompt: str, size: str | None = None, ref_images: list[str] | None = None
    ) -> dict[str, Any]:
        captured["generate"] = {"prompt": prompt, "size": size, "ref_images": ref_images}
        return {"url": "https://cdn/gen.png", "size": "1600x900", "model": "img-model"}

    async def fake_download(url: str, name: str) -> str:
        captured["download"] = (url, name)
        return f"/assets/{name}.png"

    monkeypatch.setattr(illustrate_mod, "search", fake_search)
    monkeypatch.setattr(illustrate_mod, "generate_image", fake_generate)
    monkeypatch.setattr(illustrate_mod, "download_asset", fake_download)

    article = {
        "title": "文章",
        "sections": [{"id": "s1", "heading": "章节一", "imageHint": " 画面主体 ", "markdown": ""}],
    }
    res = await illustrate_mod.run_illustrate(article, options={"fallback": True})

    assert captured["search"] == ("画面主体", 6, "image")
    assert res["degraded"] is True
    assert res["note"] == "占位"
    sec = res["sections"][0]
    assert sec["sectionId"] == "s1"
    assert sec["heading"] == "章节一"
    assert sec["query"] == "画面主体"
    assert sec["error"] == ""
    cand = sec["candidates"][0]
    assert cand["kind"] == "generated"
    assert cand["imageUrl"].startswith("/assets/illu-")
    assert cand["imageUrl"].endswith("-0.png")
    assert cand["remoteUrl"] == "https://cdn/gen.png"
    assert cand["caption"] == "示意图：章节一"
    assert cand["siteName"] == "AI 生成"
    assert cand["score"] == 0
    assert cand["credit"] == {"text": "示意图由 img-model 生成，非真实照片", "url": ""}
    assert sec["chosenId"] == cand["id"] == hash_id(cand["imageUrl"] + "0")
    assert captured["generate"] == {
        "prompt": (
            "为一篇中文文章绘制章节配图，写实新闻摄影风格，画面干净专业，不要出现任何文字和水印。\n"
            "文章主题：文章\n本节主题：章节一\n正文依据：\n画面内容： 画面主体 "
        ),
        "size": "1600x900",
        "ref_images": None,
    }
    assert captured["download"][0] == "https://cdn/gen.png"
    assert captured["download"][1].endswith("-0")


async def test_run_illustrate_generation_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_search(query: str, **kwargs: Any) -> dict:
        return {"provider": "mock", "degraded": True, "note": "", "hits": []}

    async def fake_generate(**kwargs: Any) -> dict:
        raise RuntimeError("模型限流")

    monkeypatch.setattr(illustrate_mod, "search", fake_search)
    monkeypatch.setattr(illustrate_mod, "generate_image", fake_generate)

    res = await illustrate_mod.run_illustrate(
        {"title": "T", "sections": [{"id": "s1", "heading": "H", "imageHint": "", "markdown": ""}]},
        options={"fallback": True},
    )
    sec = res["sections"][0]
    assert sec["query"] == "T H 现场 照片"
    assert sec["candidates"] == []
    assert sec["chosenId"] is None
    assert sec["error"] == "模型限流"


@pytest.mark.parametrize("score", [None, 69, 70, 84, 85])
async def test_illustration_selection(monkeypatch: pytest.MonkeyPatch, score: int | None) -> None:
    calls = []
    pages_seen = []

    async def plan(*args: Any, **kwargs: Any) -> tuple:
        return {"zh": "现场", "en": "event"}, None

    async def search(query: str, **kwargs: Any) -> dict:
        calls.append(query)
        return {"hits": [{"url": query}]}

    async def collect(pages: list, section: dict) -> list:
        pages_seen.extend(page["url"] for page in pages)
        return [{"id": url, "imageUrl": url, "score": 250} for url in ("reserved", calls[-1])]

    async def review(*args: Any, **kwargs: Any) -> Completion:
        if score is None:
            raise RuntimeError("unavailable")
        return Completion(text=json.dumps(dict.fromkeys(illustrate_mod.WEIGHTS, score)))

    monkeypatch.setattr(illustrate_mod, "complete_json", plan)
    monkeypatch.setattr(illustrate_mod, "search", search)
    monkeypatch.setattr(illustrate_mod, "collect_from_pages", collect)
    monkeypatch.setattr(illustrate_mod, "complete", review)
    locked = {
        "sectionId": "a",
        "locked": True,
        "chosenId": "a1",
        "candidates": [{"id": "a1", "imageUrl": "reserved"}],
    }
    article = {"sections": [{"id": "a"}, {"id": "b", "heading": "现场", "markdown": "报道[0]"}]}
    result = await illustrate_mod.run_illustrate(
        article,
        previous={"sections": [locked]},
        sources=[{"url": "source"}],
        options={"fallback": False},
    )
    first, second = result["sections"]
    assert first == locked and pages_seen[0] == "source"
    assert calls == (["现场", "event"] if score is None or score < 70 else ["现场"])
    assert [item["imageUrl"] for item in second["candidates"]] == calls
    assert second["chosenId"] == ("现场" if score == 85 else None)


@pytest.mark.parametrize("score", [84, 85])
async def test_auto_generate_below_threshold(monkeypatch: pytest.MonkeyPatch, score: int) -> None:
    generated = []

    async def search(query: str, **kwargs: Any) -> dict:
        return {"hits": [{"url": query}]}

    async def collect(*args: Any) -> list:
        return [{"imageUrl": "photo", "id": "photo", "score": 200}]

    async def review(*args: Any, **kwargs: Any) -> Completion:
        return Completion(text=json.dumps({"fit": score}))

    async def generate(section: dict, article: dict, index: int) -> dict:
        generated.append((section["markdown"], section["imageHint"]))
        return {"id": "ai", "kind": "generated", "imageUrl": "ai"}

    monkeypatch.setattr(illustrate_mod, "search", search)
    monkeypatch.setattr(illustrate_mod, "collect_from_pages", collect)
    monkeypatch.setattr(illustrate_mod, "complete", review)
    monkeypatch.setattr(illustrate_mod, "make_illustration", generate)
    result = await illustrate_mod.run_illustrate(
        {"sections": [{"id": "s", "heading": "航天", "markdown": "火箭回收"}]},
        options={"sectionId": "s", "query": "着陆平台"},
    )
    section = result["sections"][0]
    assert generated == ([("火箭回收", "着陆平台")] if score < 85 else [])
    assert section["chosenId"] == ("ai" if score < 85 else "photo")
    assert section["candidates"][-1]["id"] == "photo"


async def test_section_search_preserves_upload(monkeypatch: pytest.MonkeyPatch) -> None:
    queries = []

    async def search(query: str, **kwargs: Any) -> dict:
        queries.append(query)
        return {"hits": []}

    monkeypatch.setattr(illustrate_mod, "search", search)
    upload = {"id": "local", "imageUrl": "local", "kind": "uploaded"}
    saved = [{"sectionId": "a"}, {"sectionId": "b", "chosenId": "local", "candidates": [upload]}]
    result = await illustrate_mod.run_illustrate(
        {"sections": [{"id": "a"}, {"id": "b", "heading": "B"}]},
        previous={"sections": saved},
        options={"sectionId": "b", "query": "现场"},
    )
    assert queries == ["现场"] and result["sections"][0] == saved[0]
    assert result["sections"][1]["chosenId"] == "local"


async def test_run_illustrate_verify_ranks_with_vision(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_search(query: str, **kwargs: Any) -> dict:
        return {
            "provider": "ark",
            "degraded": False,
            "note": "",
            "hits": [
                {"title": "p", "url": "https://news.example.com/a", "snippet": "", "date": ""}
            ],
        }

    async def fake_extract(url: str, *, limit: int = 8) -> list[dict[str, Any]]:
        return [
            {
                "imageUrl": "https://img.example.com/x.jpg",
                "pageUrl": url,
                "pageTitle": "t",
                "siteName": "s",
                "caption": "",
                "score": 40,
            }
        ]

    async def fake_probe(url: str, *, min_width: int = 600) -> dict[str, Any]:
        return {"ok": True, "bytes": 9000, "contentType": "image/jpeg", "width": 900, "height": 600}

    vision_calls: list[dict[str, Any]] = []

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        vision_calls.append({"role": role, **kwargs})
        return Completion(text='判断：{"fit": 95, "reason": "很贴题", "caption": "新图注"}')

    monkeypatch.setattr(illustrate_mod, "search", fake_search)
    monkeypatch.setattr(illustrate_mod, "extract_images", fake_extract)
    monkeypatch.setattr(illustrate_mod, "probe_image", fake_probe)
    monkeypatch.setattr(illustrate_mod, "complete", fake_complete)

    article = {
        "title": "文章",
        "sections": [{"id": "s1", "heading": "章节", "imageHint": "画面", "markdown": ""}],
    }
    res = await illustrate_mod.run_illustrate(article, verify=True)

    cand = res["sections"][0]["candidates"][0]
    assert cand["score"] == 63
    assert isinstance(cand["score"], int)
    assert cand["visionFit"] == 95
    assert cand["visionReason"] == "很贴题"
    assert cand["caption"] == "新图注"
    assert vision_calls[0]["role"] == "vision"
    assert vision_calls[0]["images"] == ["https://img.example.com/x.jpg"]
    assert vision_calls[0]["system"] == illustrate_mod.VISION_SYSTEM
    assert "文章：文章\n章节：章节\n期望画面：画面" in vision_calls[0]["prompt"]


async def test_run_illustrate_uses_research_images_first(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_search(query: str, **kwargs: Any) -> dict:
        raise AssertionError("资料图片已达标时不应再搜图")

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        return Completion(text='{"fit": 92, "reason": "贴合", "caption": "资料图"}')

    monkeypatch.setattr(illustrate_mod, "search", fail_search)
    monkeypatch.setattr(illustrate_mod, "complete", fake_complete)

    article = {
        "title": "文章",
        "sections": [{"id": "s1", "heading": "芯片产线", "imageHint": "芯片产线", "markdown": ""}],
    }
    research_images = [
        {
            "id": "img1",
            "kind": "original",
            "imageUrl": "https://img.example.com/research.jpg",
            "pageUrl": "https://news.example.com/a",
            "pageTitle": "芯片产线报道",
            "pageDate": "2026-01-01",
            "caption": "芯片产线现场",
            "siteName": "news.example.com",
            "width": 1600,
            "height": 900,
            "credit": {"text": "图片来源：news.example.com", "url": "https://news.example.com/a"},
        }
    ]
    res = await illustrate_mod.run_illustrate(article, images=research_images, verify=True)
    section = res["sections"][0]
    assert section["chosenId"] == "img1"
    assert section["candidates"][0]["imageUrl"] == "https://img.example.com/research.jpg"
    assert section["candidates"][0]["visionFit"] == 92
    assert section["candidates"][0]["score"] > 0


async def test_vision_rank_fallback_on_bad_json(monkeypatch: pytest.MonkeyPatch) -> None:
    async def bad_complete(role: str, **kwargs: Any) -> Completion:
        return Completion(text="没有 JSON")

    monkeypatch.setattr(illustrate_mod, "complete", bad_complete)
    candidates = [
        {"id": "a", "score": 90, "caption": "原图注"},
        {"id": "b", "score": 80, "caption": "x"},
    ]
    got = await illustrate_mod.vision_rank(
        candidates, {"heading": "H", "imageHint": ""}, {"title": "T"}
    )
    assert [c["id"] for c in got] == ["a", "b"]
    assert got[0]["caption"] == "原图注"


# ---------- 第 6 步：封面 ----------


async def test_run_cover_success(monkeypatch: pytest.MonkeyPatch) -> None:
    prompts: list[str] = []

    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        prompts.append(kwargs["prompt"])
        return (
            {
                "concept": "概念",
                "subject": "主体",
                "scene": "场景",
                "palette": "",
                "mood": "",
                "negative": "文字",
            },
            Completion(text=""),
        )

    gen_calls: list[dict[str, Any]] = []

    async def fake_generate(
        *, prompt: str, size: str | None = None, ref_images: list[str] | None = None
    ) -> dict[str, Any]:
        gen_calls.append({"prompt": prompt, "size": size, "ref_images": ref_images})
        if len(gen_calls) == 2:
            raise RuntimeError("第二张失败")
        return {"url": f"https://cdn/c{len(gen_calls)}.png", "size": size, "model": "img-m"}

    async def fake_download(url: str, name: str) -> str:
        return f"/assets/{name}.png"

    monkeypatch.setattr(cover_mod, "complete_json", fake_complete_json)
    monkeypatch.setattr(cover_mod, "generate_image", fake_generate)
    monkeypatch.setattr(cover_mod, "download_asset", fake_download)

    article = {
        "title": "标题",
        "subtitle": "副标题",
        "sections": [
            {
                "heading": "一",
                "markdown": "# 一\n**正文** [链接](https://x) `code` " + "字" * 500,
            }
        ],
    }
    illustrations = {
        "sections": [
            {
                "chosenId": "a",
                "candidates": [{"id": "a", "kind": "original", "imageUrl": "https://img/real.jpg"}],
            }
        ]
    }
    events: list[dict[str, Any]] = []
    res = await cover_mod.run_cover(
        article,
        illustrations,
        {"style": "photo", "count": 3, "extra": "更亮"},
        on_progress=events.append,
        research={
            "images": [
                {"imageUrl": "https://img/research-1.jpg"},
                {"imageUrl": "https://img/real.jpg"},
                {"imageUrl": "https://img/research-2.jpg"},
                {"imageUrl": "https://img/research-3.jpg"},
            ]
        },
    )
    assert res["materials"] == [
        "https://img/real.jpg",
        "https://img/research-1.jpg",
        "https://img/research-2.jpg",
    ]

    assert events == [{"stage": "brief", "message": "正在读正文、提炼封面创意…"}]
    assert prompts[0].startswith(
        "标题：标题\n导语：副标题\n正文节选：\n## 一\n一 正文 链接 code " + "字" * 40
    )
    assert "期望风格：写实摄影\n额外要求：更亮" in prompts[0]
    assert res["brief"] == {
        "concept": "概念",
        "subject": "主体",
        "scene": "场景",
        "palette": "",
        "mood": "",
        "negative": "文字",
    }
    assert res["style"] == "photo"
    assert res["size"] == "2048x1152"
    assert "风格：写实新闻摄影风格，自然光，浅景深，高细节，真实质感" in res["prompt"]
    assert "参考图提供的是文章中的真实画面素材" in res["prompt"]
    assert res["prompt"].endswith("二维码、边框；文字。")

    assert [v["id"] for v in res["variants"]] == ["cv0", "cv1", "cv2"]
    assert res["variants"][0]["remoteUrl"] == "https://cdn/c1.png"
    assert res["variants"][0]["imageUrl"].startswith("/assets/cover-")
    assert res["variants"][0]["imageUrl"].endswith("-0.png")
    assert res["variants"][0]["size"] == "2048x1152"
    assert res["variants"][0]["model"] == "img-m"
    assert res["variants"][1] == {"id": "cv1", "error": "第二张失败"}
    assert res["variants"][2]["remoteUrl"] == "https://cdn/c3.png"
    assert res["chosenId"] == "cv0"
    assert res["error"] == ""

    assert gen_calls[0]["prompt"] == res["prompt"]
    assert gen_calls[1]["prompt"] == res["prompt"] + "\n换一个不同的构图与视角。"
    assert all(c["size"] == "2048x1152" for c in gen_calls)
    assert all(c["ref_images"] == res["materials"] for c in gen_calls)


async def test_run_cover_defaults_and_all_fail(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        raise RuntimeError("llm down")

    gen_count = {"n": 0}

    async def fake_generate(**kwargs: Any) -> dict[str, Any]:
        gen_count["n"] += 1
        raise RuntimeError("img down")

    monkeypatch.setattr(cover_mod, "complete_json", fake_json)
    monkeypatch.setattr(cover_mod, "generate_image", fake_generate)

    res = await cover_mod.run_cover({"title": "T", "sections": []}, None)
    assert res["brief"] == {
        "concept": "围绕「T」的主题视觉",
        "subject": "T",
        "scene": "居中构图，上方留出标题空间",
        "palette": "",
        "mood": "",
        "negative": "",
        "error": "llm down",
    }
    assert res["style"] == "editorial"
    assert res["size"] == "2048x1152"
    assert res["materials"] == []
    assert gen_count["n"] == 2
    assert [v["id"] for v in res["variants"]] == ["cv0", "cv1"]
    assert res["chosenId"] is None
    assert res["error"] == "img down"
    assert "参考图" not in res["prompt"]


async def test_run_cover_count_clamped_and_no_materials(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        return {"subject": "S"}, Completion(text="")

    calls: list[dict[str, Any]] = []

    async def fake_generate(**kwargs: Any) -> dict[str, Any]:
        calls.append(kwargs)
        return {"url": "https://cdn/ok.png", "size": "1x1", "model": "m"}

    async def fake_download(url: str, name: str) -> str:
        return f"/assets/{name}.png"

    monkeypatch.setattr(cover_mod, "complete_json", fake_json)
    monkeypatch.setattr(cover_mod, "generate_image", fake_generate)
    monkeypatch.setattr(cover_mod, "download_asset", fake_download)

    res = await cover_mod.run_cover(
        {"title": "T", "sections": []},
        None,
        {"count": 1, "useMaterials": False, "style": "unknown"},
    )
    assert len(calls) == 1
    assert res["style"] == "unknown"
    assert res["brief"]["subject"] == "S"
    assert res["materials"] == []

    res4 = await cover_mod.run_cover({"title": "T", "sections": []}, None, {"count": 9})
    assert len(res4["variants"]) == 4
    assert res4["chosenId"] == "cv0"


async def test_run_illustrate_search_exception_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    async def boom_search(query: str, **kwargs: Any) -> dict:
        raise RuntimeError("search down")

    async def fake_generate(**kwargs: Any) -> dict[str, Any]:
        return {"url": "https://cdn/g.png", "size": "1600x900", "model": "m"}

    async def fake_download(url: str, name: str) -> str:
        return f"/assets/{name}.png"

    monkeypatch.setattr(illustrate_mod, "search", boom_search)
    monkeypatch.setattr(illustrate_mod, "generate_image", fake_generate)
    monkeypatch.setattr(illustrate_mod, "download_asset", fake_download)

    res = await illustrate_mod.run_illustrate(
        {"title": "T", "sections": [{"id": "s1", "heading": "H", "imageHint": "", "markdown": ""}]},
        options={"fallback": True},
    )
    assert res["degraded"] is True
    sec = res["sections"][0]
    assert sec["candidates"][0]["kind"] == "generated"
    assert sec["chosenId"] == sec["candidates"][0]["id"]
