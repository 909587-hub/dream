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
                        "url": "https://a.com/1?utm_source=1",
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

    async def fake_fetch_page(url: str, *, image_limit: int = 4) -> dict[str, Any]:
        return {
            "ok": True,
            "url": url,
            "title": "T",
            "siteName": "a.com",
            "text": f"这是 {url} 的整篇正文内容，包含关键细节。",
            "textLength": 24,
            "truncated": False,
            "images": [
                {
                    "imageUrl": f"{url}/img.jpg",
                    "pageUrl": url,
                    "pageTitle": "T",
                    "caption": "现场图",
                }
            ],
        }

    saved_assets: list[tuple[str, bytes, str]] = []

    async def fake_fetch_image(url: str, *, min_width: int = 600) -> dict[str, Any]:
        assert min_width == 480
        return {
            "ok": True,
            "width": 1200,
            "height": 800,
            "bytes": 1000,
            "contentType": "image/png",
            "data": b"IMGDATA",
            "imageUrl": url,
        }

    def fake_save_asset_bytes(name: str, data: bytes, ext: str = ".jpg") -> str:
        saved_assets.append((name, data, ext))
        return f"/assets/{name}{ext}"

    monkeypatch.setattr(research_mod, "fetch_page", fake_fetch_page)
    monkeypatch.setattr(research_mod, "fetch_image", fake_fetch_image)
    monkeypatch.setattr(research_mod, "save_asset_bytes", fake_save_asset_bytes)

    events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        events.append(payload)

    res = await research_mod.run_research("AI 芯片", notes="偏技术", on_progress=on_progress)

    assert res["topic"] == "AI 芯片"
    assert res["angles"] == ["AI 芯片 进展", "AI 芯片 影响"]
    assert res["degraded"] is True
    assert res["note"] == "占位说明"
    assert [s["url"] for s in res["sources"]] == ["https://a.com/1?utm_source=1", "https://b.com/2"]
    assert res["sources"][0]["angle"] == "AI 芯片 进展"
    assert res["sources"][0]["index"] == 0
    assert res["sources"][1]["angle"] == "AI 芯片 影响"
    assert res["sources"][1]["index"] == 1
    # 整篇正文已保存
    assert res["sources"][0]["contentStatus"] == "ok"
    assert res["sources"][0]["content"].startswith(
        "这是 https://a.com/1?utm_source=1 的整篇正文内容"
    )
    assert res["sources"][0]["contentLength"] == 24
    assert res["sources"][0]["finalUrl"] == "https://a.com/1?utm_source=1"
    # 配图已落盘为本地 assets，同时保留远程地址
    first_url = "https://a.com/1?utm_source=1/img.jpg"
    second_url = "https://b.com/2/img.jpg"
    assert [im["imageUrl"] for im in res["images"]] == [
        f"/assets/research-{hash_id(first_url)}.png",
        f"/assets/research-{hash_id(second_url)}.png",
    ]
    assert [im["remoteUrl"] for im in res["images"]] == [first_url, second_url]
    assert res["images"][0]["kind"] == "original"
    assert res["images"][0]["saved"] is True
    assert res["images"][0]["sourceIndex"] == 0
    assert res["images"][1]["sourceIndex"] == 1
    assert res["images"][0]["width"] == 1200
    assert res["images"][0]["credit"]["text"].startswith("图片来源：a.com")
    assert [(name, data, ext) for name, data, ext in saved_assets] == [
        (f"research-{hash_id(first_url)}", b"IMGDATA", ".png"),
        (f"research-{hash_id(second_url)}", b"IMGDATA", ".png"),
    ]
    assert res["digest"] == {
        "summary": "概述",
        "angles": ["角度1"],
        "facts": [{"point": "事实1", "sourceIndex": 0}],
        "quotes": [{"text": "话1", "speaker": "人"}],
        "gaps": ["缺数据"],
    }

    assert calls["angles"][0] == "选题：AI 芯片\n补充要求：偏技术"
    digest_prompt = calls["digest"][0]
    assert digest_prompt.startswith("选题：AI 芯片\n补充要求：偏技术\n\n检索结果：\n")
    assert "[0] T1" in digest_prompt
    assert "    站点：a.com | 2026-01-01" in digest_prompt
    assert (
        "    正文：这是 https://a.com/1?utm_source=1 的整篇正文内容，包含关键细节。"
        in digest_prompt
    )
    assert "[1] T4" in digest_prompt
    assert set(calls["search"]) == {
        ("AI 芯片 进展", 8, "research"),
        ("AI 芯片 影响", 8, "research"),
    }
    assert [e["stage"] for e in events] == ["angles", "search", "fetch", "digest"]
    assert events[1]["angles"] == ["AI 芯片 进展", "AI 芯片 影响"]


def test_canonical_url_and_title_dedupe() -> None:
    assert research_mod.canonical_url_key("https://www.A.com/x/?a=1#frag") == "a.com/x?a=1"
    assert research_mod.canonical_url_key("http://a.com:80/x?utm_source=t&spm=1") == "a.com/x"
    assert research_mod.canonical_url_key("https://a.com") == "a.com"
    assert research_mod.canonical_url_key("https://a.com/news?id=1") == "a.com/news?id=1"
    assert research_mod.canonical_url_key("https://a.com/news?id=2") == "a.com/news?id=2"
    assert research_mod.canonical_url_key("not a url") == "not a url"

    existing = [{"title": "T2", "url": "https://a.com/1?utm_source=1"}]
    hits = [
        {"title": "T2", "url": "https://www.a.com/1#frag"},
        {"title": "深度观察：AI 芯片产业的最新变化", "url": "https://b.com/2"},
        {"title": "深度观察：AI芯片产业的最新变化！", "url": "https://c.com/3"},
        {"title": "另一篇独立文章", "url": "https://d.com/4?utm=1"},
        {"title": "另一篇独立文章", "url": "https://e.com/5"},
    ]
    out = research_mod.dedupe_hits(existing, hits, "角度")
    assert [h["url"] for h in out] == [
        "https://b.com/2",
        "https://d.com/4?utm=1",
        "https://e.com/5",
    ]
    assert [h["index"] for h in out] == [1, 2, 3]
    assert all(h["angle"] == "角度" for h in out)


async def test_fetch_skips_placeholder_and_failed_pages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        if "互补检索词" in (kwargs.get("system") or ""):
            return {"angles": ["q1"]}, Completion(text="")
        return {"summary": "s", "facts": [], "quotes": [], "gaps": []}, Completion(text="")

    async def fake_search(query: str, **kwargs: Any) -> dict:
        return {
            "degraded": False,
            "note": "",
            "hits": [
                {
                    "title": "占位",
                    "url": "https://example.com/p",
                    "snippet": "x",
                    "placeholder": True,
                },
                {"title": "正常页面", "url": "https://ok.com/a", "snippet": "s", "site": "ok.com"},
                {
                    "title": "失败页面",
                    "url": "https://bad.com/b",
                    "snippet": "s2",
                    "site": "bad.com",
                },
                {
                    "title": "空页面",
                    "url": "https://empty.com/c",
                    "snippet": "s3",
                    "site": "empty.com",
                },
            ],
        }

    async def fake_fetch_page(url: str, *, image_limit: int = 4) -> dict[str, Any]:
        if url == "https://bad.com/b":
            return {"ok": False, "reason": "HTTP 403"}
        if url == "https://empty.com/c":
            return {"ok": True, "url": url, "text": "  ", "images": []}
        return {
            "ok": True,
            "url": url,
            "text": "正文",
            "textLength": 2,
            "truncated": False,
            "images": [],
        }

    async def fail_fetch_image(url: str, *, min_width: int = 600) -> dict[str, Any]:
        raise AssertionError("不应请求占位或失败页面的图片")

    monkeypatch.setattr(research_mod, "complete_json", fake_complete_json)
    monkeypatch.setattr(research_mod, "search", fake_search)
    monkeypatch.setattr(research_mod, "fetch_page", fake_fetch_page)
    monkeypatch.setattr(research_mod, "fetch_image", fail_fetch_image)

    res = await research_mod.run_research("主题")
    statuses = [s["contentStatus"] for s in res["sources"]]
    assert statuses == ["skipped", "ok", "failed", "empty"]
    assert res["sources"][0]["contentError"] == "占位资料，跳过抓取"
    assert res["sources"][1]["content"] == "正文"
    assert res["sources"][2]["content"] == ""
    assert res["sources"][2]["contentError"] == "HTTP 403"
    assert res["sources"][3]["contentError"] == "未提取到正文"
    assert res["images"] == []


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

    async def no_images(url: str, *, image_limit: int = 4) -> dict[str, Any]:
        return {"ok": True, "url": url, "text": "全文", "images": []}

    monkeypatch.setattr(research_mod, "fetch_page", no_images)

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
        "sources": [{"title": "来源A", "site": "a.com", "content": "来源A的完整正文内容"}],
    }
    res = await outline_mod.run_outline(
        "主题", research, {"words": 2000, "style": "轻松", "extra": "多一点数据"}
    )

    assert captured["role"] == "outline"
    assert captured["system"] == outline_mod.SYSTEM
    prompt = captured["prompt"]
    assert prompt.startswith("选题：主题\n目标字数：约 2000 字\n额外要求：多一点数据\n\n")
    assert "[0] 来源A（a.com）\n来源A的完整正文内容" in prompt
    assert "语言风格：轻松" not in prompt and "轻松" not in prompt
    assert "资料概述：概述" not in prompt
    assert "事实" not in prompt and "引述" not in prompt
    assert "资料缺口" not in prompt and "缺口1" not in prompt

    assert res["title"] == "主题"
    assert "tone" not in res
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
        "选题：主题\n目标字数：约 2000 字\n\n（暂无资料，请基于选题本身给出合理大纲）"
    )
    assert res["sections"] == []
    assert res["title"] == "主题"
    assert res["titleCandidates"] == ["主题"]
    assert res["endingQuestion"] == ""
    assert "tone" not in res


async def test_run_outline_parses_title_candidates_and_ending_question(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        return (
            {
                "title": "主标题",
                "titleCandidates": [
                    " 候选一 ",
                    "候选二",
                    "候选一",
                    "",
                    "候选三",
                    "候选四",
                    "候选五",
                    "候选六",
                ],
                "endingQuestion": " 你会怎么选？ ",
                "sections": [{"heading": "第一节"}],
            },
            Completion(text=""),
        )

    monkeypatch.setattr(outline_mod, "complete_json", fake_complete_json)
    res = await outline_mod.run_outline("主题")
    assert res["titleCandidates"] == ["候选一", "候选二", "候选三", "候选四", "候选五"]
    assert res["endingQuestion"] == "你会怎么选？"


def test_outline_prompt_asks_for_title_candidates_and_judgment_headings() -> None:
    assert '"titleCandidates"' in outline_mod.SYSTEM
    assert '"endingQuestion"' in outline_mod.SYSTEM
    assert "标题候选给 3–5 个" in outline_mod.SYSTEM
    assert "判断句" in outline_mod.SYSTEM
    assert "问句式小标题最多连续 1 个" in outline_mod.SYSTEM


# ---------- 第 3 步：正文 ----------


async def test_outline_uses_brief_not_audit_notes(monkeypatch: pytest.MonkeyPatch) -> None:
    async def model(role: str, **kwargs: Any) -> tuple:
        prompt = kwargs["prompt"]
        assert "AI行业变化" in prompt and "[1] 案例" in prompt
        assert "案例网页的完整正文，营收增长 30%。" in prompt
        assert "创作方向：\n- 真正主题：AI行业变化" in prompt
        assert "行业概览" not in prompt
        assert "关键事实" not in prompt and "营收增长 30%（来源" not in prompt
        assert "可用引述" not in prompt and "增长仍在继续" not in prompt
        assert "待核查笔记" not in prompt and "占位页" not in prompt
        return {"sections": [{"heading": "效率变化"}]}, None

    monkeypatch.setattr(outline_mod, "complete_json", model)
    await outline_mod.run_outline(
        "大睡理论",
        {
            "brief": {"theme": "AI行业变化", "question": "效率怎么变"},
            "digest": {
                "summary": "行业概览",
                "facts": [{"kind": "数据：", "point": "营收增长 30%", "sourceIndex": 1}],
                "quotes": [{"speaker": "张总", "text": "增长仍在继续", "sourceIndex": 1}],
                "gaps": ["待核查笔记"],
            },
            "sources": [
                {"title": "占位页", "placeholder": True, "content": "不应出现"},
                {
                    "title": "案例",
                    "site": "case.com",
                    "content": "案例网页的完整正文，营收增长 30%。",
                },
            ],
        },
    )


async def test_outline_style_comes_only_from_author(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, Any] = {}

    async def model(role: str, **kwargs: Any) -> tuple:
        captured.update(kwargs)
        return {"sections": []}, None

    monkeypatch.setattr(outline_mod, "complete_json", model)
    await outline_mod.run_outline(
        "主题",
        None,
        {
            "words": 2000,
            "style": "旧项目残留的项目风格",
            "author": {"name": "阑夕", "style": "观察体商业评论", "habits": "判断先行"},
        },
    )
    prompt = captured["prompt"]
    assert "语言风格：观察体商业评论" in prompt
    assert "写作习惯：判断先行" in prompt
    assert "旧项目残留的项目风格" not in prompt
    assert "文风：" not in prompt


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


async def test_run_content_prompt_includes_ids_and_aligns_mismatched_sections(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts: list[str] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        prompts.append(kwargs["prompt"])
        # 模型改错 id、换了正文字段名，但标题仍在：应按标题对齐回大纲顺序
        return {
            "intro": "引",
            "sections": [
                {"id": "wrong-1", "heading": "第二节 标题", "content": "第二节正文"},
                {"id": "wrong-2", "heading": "第一节 标题", "markdown": "第一节正文"},
            ],
        }, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    outline = {
        "title": "T",
        "targetWords": 100,
        "sections": [
            {"id": "s1", "heading": "第一节 标题"},
            {"id": "s2", "heading": "第二节 标题"},
        ],
    }
    article = await content_mod.run_content(outline, {})

    assert "（id：s1）第一节 标题" in prompts[0]
    assert "（id：s2）第二节 标题" in prompts[0]
    assert [section["id"] for section in article["sections"]] == ["s1", "s2"]
    assert "第一节正文" in article["sections"][0]["markdown"]
    assert "第二节正文" in article["sections"][1]["markdown"]


async def test_run_content_accepts_sections_mapping_by_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def model(role: str, **kwargs: Any) -> tuple:
        return {"intro": "引", "sections": {"s2": "第二节正文", "s1": "第一节正文"}}, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    outline = {
        "title": "T",
        "targetWords": 100,
        "sections": [
            {"id": "s1", "heading": "第一节 标题"},
            {"id": "s2", "heading": "第二节 标题"},
        ],
    }
    article = await content_mod.run_content(outline, {})
    assert [section["id"] for section in article["sections"]] == ["s1", "s2"]
    assert "第一节正文" in article["sections"][0]["markdown"]
    assert "第二节正文" in article["sections"][1]["markdown"]


async def test_run_content_retries_once_on_bad_structure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[str] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        calls.append(kwargs["prompt"])
        if len(calls) == 1:
            return {"intro": "引", "sections": [{"id": "s1", "body": ""}]}, None
        return {"intro": "引", "sections": [{"id": "s1", "body": "正文"}]}, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    outline = {"title": "T", "targetWords": 100, "sections": [{"id": "s1", "heading": "题"}]}
    article = await content_mod.run_content(outline, {})
    assert len(calls) == 2
    assert "不符合要求" in calls[1]
    assert "正文" in article["sections"][0]["markdown"]


async def test_run_content_generates_long_article_in_one_whole_call(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[dict[str, Any]] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        seen.append({"role": role, **kwargs})
        return {
            "intro": "开场。",
            "sections": [
                {"id": "s1", "body": "```markdown\n## 第一节 标题\n\n第一段内容 [1]。\n```"},
                {"id": "s2", "body": "# 第二节 标题\n\n第二段内容。"},
            ],
        }, None

    monkeypatch.setattr(content_mod, "complete_json", model)

    outline = {
        "title": "文章标题",
        "subtitle": "导语",
        "angle": "角度",
        "audience": "读者",
        "targetWords": 4200,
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
            {"title": "源0", "site": "s0", "snippet": "摘0", "content": "源0完整正文"},
            {"title": "源1", "site": "s1", "snippet": "摘1", "content": "源1完整正文"},
        ],
        "digest": {
            "facts": [{"point": "事实1", "sourceIndex": 1}],
            "quotes": [{"speaker": "专家", "text": "引述1", "sourceIndex": 1}],
        },
    }
    events: list[dict[str, Any]] = []

    async def on_progress(payload: dict[str, Any]) -> None:
        events.append(payload)

    res = await content_mod.run_content(outline, research, on_progress=on_progress)

    # 长文也只调用一次 writer，整篇一次写成
    assert len(seen) == 1
    assert seen[0]["role"] == "writer"
    assert seen[0]["system"] == content_mod.FULL_SYSTEM
    assert "一次写成完整文章" in seen[0]["system"]
    prompt = seen[0]["prompt"]
    assert "大纲（sections[].id 必须原样照抄每节的 id）：" in prompt
    assert (
        "1. （id：s1）第一节 标题\n   本节要讲清楚：摘要1\n   要点：要点1\n   建议字数：300\n   重点参考素材：[1]\n2. （id：s2）第二节 标题\n   建议字数：500"
        in prompt
    )
    assert "参考素材（资料原文，全部可用资料都在这里" in prompt
    assert "[1] 源1（s1）\n源1完整正文" in prompt
    # 整篇写作：大纲没挂的源 0 同样提供给正文模型，不再按章节截取素材
    assert "[0] 源0（s0）\n源0完整正文" in prompt
    assert "摘1" not in prompt
    assert "事实1" not in prompt and "引述1" not in prompt
    assert "语言风格" not in prompt
    assert "全文含前言和小标题共约4200字" in prompt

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
    assert events == [{"stage": "draft", "message": "正在按创作方向撰写全文…"}]


async def test_run_content_without_research(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        seen.append(kwargs["prompt"])
        return {"intro": "引", "sections": [{"id": "s1", "body": "正文"}]}, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    res = await content_mod.run_content(
        {
            "title": "T",
            "targetWords": 4200,
            "sections": [{"id": "s1", "heading": "H", "wordBudget": 100}],
        }
    )
    assert "创作方向：按原始选题与大纲" in seen[0]
    assert "无参考素材，不得编造具体数据或引语" in seen[0]
    assert "全文含前言和小标题共约4200字" in seen[0]
    assert "语言风格" not in seen[0]
    assert res["sections"][0]["markdown"] == "## H\n\n正文"


async def test_run_content_uses_ending_question_and_opening_guidance(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: list[str] = []

    async def model(role: str, **kwargs: Any) -> tuple:
        seen.append(kwargs["prompt"])
        return {"intro": "引", "sections": [{"id": "s1", "body": "正文"}]}, None

    monkeypatch.setattr(content_mod, "complete_json", model)
    await content_mod.run_content(
        {
            "title": "T",
            "targetWords": 2000,
            "endingQuestion": "如果公司让你选，你会怎么选？",
            "sections": [{"id": "s1", "heading": "H", "wordBudget": 100}],
        }
    )
    assert "结尾提问：如果公司让你选，你会怎么选？" in seen[0]
    assert "前言前三段" in content_mod.FULL_SYSTEM
    assert "结尾收在一句判断或一个与读者相关的问题上" in content_mod.FULL_SYSTEM
    assert "不写口号式总结" in content_mod.FULL_SYSTEM


def test_prompts_are_wechat_article_oriented() -> None:
    assert "公众号" in research_mod.BRIEF_SYSTEM
    assert "求证" in research_mod.BRIEF_SYSTEM
    assert "公众号" in outline_mod.SYSTEM
    assert "公众号" in content_mod.FULL_SYSTEM
    assert "分析、判断和过渡不必强加引用" in content_mod.FULL_SYSTEM
    assert "必须依据给定资料，并在句末用 [n] 标注" not in content_mod.FULL_SYSTEM
    assert not hasattr(content_mod, "CHECK_SYSTEM")
    assert not hasattr(content_mod, "build_section_prompt")


# ---------- 第 4 步：配图 ----------


async def test_collect_from_pages_filters_and_maps(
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
                },
                {
                    "imageUrl": "https://img.gov.cn/dead.jpg",
                    "pageUrl": url,
                    "pageTitle": "t",
                    "siteName": "s",
                    "caption": "",
                },
            ]
        return [
            {
                "imageUrl": "https://img.example.com/small.jpg",
                "pageUrl": url,
                "pageTitle": "其他",
                "siteName": "",
                "caption": "",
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
        "credit": {
            "text": "图片来源：中国政府网 —《关于人工智能的报道》",
            "url": "https://www.gov.cn/news/1.html",
        },
    }
    assert "score" not in hero
    assert small["siteName"] == "example.com"
    assert small["caption"] == "其他"
    assert "score" not in small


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
    assert "score" not in cand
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


@pytest.mark.parametrize("suitable", [None, False, True])
async def test_illustration_selection(
    monkeypatch: pytest.MonkeyPatch, suitable: bool | None
) -> None:
    calls = []
    pages_seen = []

    async def plan(*args: Any, **kwargs: Any) -> tuple:
        return {"zh": "现场", "en": "event"}, None

    async def search(query: str, **kwargs: Any) -> dict:
        calls.append(query)
        return {"hits": [{"url": query}]}

    async def collect(pages: list, section: dict) -> list:
        pages_seen.extend(page["url"] for page in pages)
        return [{"id": url, "imageUrl": url} for url in ("reserved", calls[-1])]

    async def review(*args: Any, **kwargs: Any) -> Completion:
        if suitable is None:
            raise RuntimeError("unavailable")
        return Completion(text=json.dumps({"suitable": suitable, "reason": "理由"}))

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
    assert calls == (["现场"] if suitable is True else ["现场", "event"])
    assert [item["imageUrl"] for item in second["candidates"]] == calls
    assert second["chosenId"] == ("现场" if suitable is True else None)
    assert all("score" not in item for item in second["candidates"])


@pytest.mark.parametrize("suitable", [False, True])
async def test_auto_generate_when_no_suitable(
    monkeypatch: pytest.MonkeyPatch, suitable: bool
) -> None:
    generated = []

    async def search(query: str, **kwargs: Any) -> dict:
        return {"hits": [{"url": query}]}

    async def collect(*args: Any) -> list:
        return [{"imageUrl": "photo", "id": "photo"}]

    async def review(*args: Any, **kwargs: Any) -> Completion:
        return Completion(text=json.dumps({"suitable": suitable, "reason": "理由"}))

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
    assert generated == ([] if suitable else [("火箭回收", "着陆平台")])
    assert section["chosenId"] == ("photo" if suitable else "ai")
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
            }
        ]

    async def fake_probe(url: str, *, min_width: int = 600) -> dict[str, Any]:
        return {"ok": True, "bytes": 9000, "contentType": "image/jpeg", "width": 900, "height": 600}

    vision_calls: list[dict[str, Any]] = []

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        vision_calls.append({"role": role, **kwargs})
        return Completion(text='判断：{"suitable": true, "reason": "很贴题", "caption": "新图注"}')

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
    assert "score" not in cand
    assert "visionFit" not in cand
    assert cand["visionOk"] is True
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
        raise AssertionError("资料图片已合适时不应再搜图")

    async def fail_terms(*args: Any, **kwargs: Any) -> list[str]:
        raise AssertionError("资料图片已合适时不应提取检索词")

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        return Completion(text='{"suitable": true, "reason": "贴合", "caption": "资料图"}')

    monkeypatch.setattr(illustrate_mod, "search", fail_search)
    monkeypatch.setattr(illustrate_mod, "search_terms", fail_terms)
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
    assert section["candidates"][0]["visionOk"] is True
    assert "score" not in section["candidates"][0]


async def test_research_local_images_reused_for_illustration_and_cover(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fail_search(query: str, **kwargs: Any) -> dict:
        raise AssertionError("资料图片已合适时不应再搜图")

    vision_calls: list[Any] = []

    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        vision_calls.append(kwargs.get("images"))
        return Completion(text='{"suitable": true, "reason": "贴合", "caption": "资料图"}')

    monkeypatch.setattr(illustrate_mod, "search", fail_search)
    monkeypatch.setattr(illustrate_mod, "complete", fake_complete)

    remote = "https://img.example.com/research.jpg"
    local = "/assets/research-img1.png"
    research_images = [
        {
            "id": "img1",
            "kind": "original",
            "imageUrl": local,
            "remoteUrl": remote,
            "saved": True,
            "sourceIndex": 0,
            "pageUrl": "https://news.example.com/a",
            "pageTitle": "芯片产线报道",
            "caption": "芯片产线现场",
            "siteName": "news.example.com",
            "width": 1600,
            "height": 900,
        }
    ]
    article = {
        "title": "文章",
        "sections": [{"id": "s1", "heading": "芯片产线", "imageHint": "芯片产线", "markdown": ""}],
    }
    res = await illustrate_mod.run_illustrate(article, images=research_images, verify=True)
    section = res["sections"][0]
    assert section["chosenId"] == "img1"
    assert section["candidates"][0]["imageUrl"] == local
    assert section["candidates"][0]["remoteUrl"] == remote
    # 视觉模型使用公网原始地址，而不是本地 /assets 路径
    assert vision_calls == [[remote]]

    # 封面参考图优先用公网原始地址
    assert cover_mod.pick_materials(None, {"images": research_images}) == [remote]
    assert cover_mod.pick_materials(None, {"images": [{"imageUrl": local}]}) == []
    illustrations = {
        "sections": [
            {
                "chosenId": "img1",
                "candidates": [
                    {"id": "img1", "kind": "original", "imageUrl": local, "remoteUrl": remote}
                ],
            }
        ]
    }
    assert cover_mod.pick_materials(illustrations, None) == [remote]


async def test_vision_rank_fallback_on_bad_json(monkeypatch: pytest.MonkeyPatch) -> None:
    async def bad_complete(role: str, **kwargs: Any) -> Completion:
        return Completion(text="没有 JSON")

    monkeypatch.setattr(illustrate_mod, "complete", bad_complete)
    candidates = [
        {"id": "a", "caption": "原图注"},
        {"id": "b", "caption": "x"},
    ]
    got = await illustrate_mod.vision_rank(
        candidates, {"heading": "H", "imageHint": ""}, {"title": "T"}
    )
    assert [c["id"] for c in got] == ["a", "b"]
    assert got[0]["caption"] == "原图注"
    assert all("visionOk" not in c for c in got)


async def test_vision_rank_puts_suitable_first(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_complete(role: str, **kwargs: Any) -> Completion:
        prompt = kwargs["prompt"]
        suitable = "bad" not in prompt
        return Completion(text=json.dumps({"suitable": suitable, "reason": "r", "caption": ""}))

    monkeypatch.setattr(illustrate_mod, "complete", fake_complete)
    candidates = [
        {"id": "bad", "imageUrl": "u-bad", "pageTitle": "bad"},
        {"id": "good", "imageUrl": "u-good", "pageTitle": "good"},
        {"id": "ok", "imageUrl": "u-ok", "pageTitle": "ok"},
    ]
    got = await illustrate_mod.vision_rank(
        candidates, {"heading": "H", "imageHint": ""}, {"title": "T"}
    )
    assert [c["id"] for c in got] == ["good", "ok", "bad"]
    assert [c.get("visionOk") for c in got] == [True, True, False]


async def test_research_candidates_prioritize_cited_source_and_keep_order() -> None:
    images = [
        {"imageUrl": "/assets/a.png", "sourceIndex": 1, "pageTitle": "A"},
        {"imageUrl": "/assets/b.png", "sourceIndex": 0, "pageTitle": "B"},
        {"imageUrl": "/assets/c.png", "sourceIndex": 2, "pageTitle": "C"},
        {"imageUrl": "/assets/d.png", "sourceIndex": 0, "pageTitle": "D"},
    ]
    section = {"heading": "H", "imageHint": "", "markdown": "正文[2]", "sourceIndexes": []}
    got = illustrate_mod.research_candidates(images, section)
    assert [c["pageTitle"] for c in got] == ["C", "A", "B", "D"]
    assert all("score" not in c for c in got)

    # 无引用时保持资料阶段原始顺序
    plain = illustrate_mod.research_candidates(images, {"heading": "H", "imageHint": ""})
    assert [c["pageTitle"] for c in plain] == ["A", "B", "C", "D"]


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
