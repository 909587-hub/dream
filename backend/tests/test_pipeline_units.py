"""流水线纯函数单测（不触网）。"""

from __future__ import annotations

import pytest

from app.pipeline import cover, layout, outline
from app.pipeline.content import clean_body, count_words
from app.pipeline.cover import build_prompt, pick_materials, strip_md
from app.pipeline.illustrate import (
    build_credit,
    build_query,
    hash_id,
)
from app.pipeline.materials import format_materials, usable_source_indexes
from app.providers.llm import Completion, LLMError, parse_loose_json

# ---------- parse_loose_json ----------


def test_parse_loose_json_fenced() -> None:
    assert parse_loose_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert parse_loose_json("```\n[1, 2]\n```") == [1, 2]


def test_parse_loose_json_with_surrounding_text() -> None:
    assert parse_loose_json('好的，结果如下：{"a": {"b": 2}} 以上') == {"a": {"b": 2}}
    assert parse_loose_json("结果：[1, 2, 3]。") == [1, 2, 3]


def test_parse_loose_json_errors() -> None:
    with pytest.raises(LLMError, match="空内容"):
        parse_loose_json("   ")
    with pytest.raises(LLMError, match="合法 JSON"):
        parse_loose_json("完全不是 JSON")


# ---------- 正文 ----------


def test_clean_body_strips_fence_and_normalizes_heading() -> None:
    assert clean_body("```markdown\n## 标题\n正文\n```", "标题") == "## 标题\n正文"
    assert clean_body("# 标题\n正文", "标题") == "## 标题\n正文"
    assert clean_body("没有标题的正文", "我的标题") == "## 我的标题\n\n没有标题的正文"


def test_count_words_cjk_and_latin() -> None:
    assert count_words("你好 world") == 3
    assert count_words("## 你好 **world** [0]") == 3
    assert count_words("") == 0


# ---------- 大纲归一化 ----------


async def test_normalize_outline_edge_cases() -> None:
    got = await outline.normalize_outline(
        {
            "sections": [
                {"heading": "  一  ", "summary": " s ", "points": "a\n\n b "},
                {"heading": "   "},
                {"heading": "二", "id": "keep", "sourceIndexes": ["2", "x", None, True, 1.5]},
            ],
            "sectionsNote": "ignored",
        }
    )
    assert got["title"] == "未命名文章"
    assert [s["heading"] for s in got["sections"]] == ["一", "二"]
    assert got["sections"][0]["id"] == "s1"
    assert got["sections"][0]["points"] == ["a", "b"]
    assert got["sections"][0]["wordBudget"] == 400
    assert got["sections"][1]["id"] == "keep"
    assert got["sections"][1]["sourceIndexes"] == [2, 0, 1, 1.5]
    assert got["targetWords"] == 800


async def test_normalize_outline_requires_section() -> None:
    with pytest.raises(ValueError, match="大纲至少需要一个章节"):
        await outline.normalize_outline({"sections": [{"heading": ""}]})
    with pytest.raises(ValueError, match="大纲至少需要一个章节"):
        await outline.normalize_outline({})


async def test_normalize_outline_keeps_title_candidates_and_ending_question() -> None:
    got = await outline.normalize_outline(
        {
            "title": "标题",
            "titleCandidates": [" 候选一 ", "", "候选二", "候选三", "候选四", "候选五", "候选六"],
            "endingQuestion": " 你会怎么选？ ",
            "sections": [{"heading": "第一节"}],
        }
    )
    assert got["titleCandidates"] == ["候选一", "候选二", "候选三", "候选四", "候选五"]
    assert got["endingQuestion"] == "你会怎么选？"


async def test_normalize_outline_clips_title_and_subtitle_to_wechat_limits() -> None:
    long_title = "标" * 80
    long_subtitle = "副" * 150
    got = await outline.normalize_outline(
        {
            "title": long_title,
            "titleCandidates": [long_title, "正常候选"],
            "subtitle": long_subtitle,
            "sections": [{"heading": "一"}],
        }
    )
    assert len(got["title"]) == outline.TITLE_MAX_CHARS
    assert got["title"].endswith("…")
    assert all(len(c) <= outline.TITLE_MAX_CHARS for c in got["titleCandidates"])
    assert len(got["subtitle"]) == outline.SUBTITLE_MAX_CHARS
    assert got["subtitle"].endswith("…")


# ---------- 配图打分 ----------


def test_hash_id_matches_js() -> None:
    assert hash_id("https://example.com/a.jpg") == "imgpmzqx4"
    assert hash_id("中文图片/测试.png") == "img6cu6bk"
    assert hash_id("https://x.com/😀.jpg") == "img15mf5kg"
    assert hash_id("") == "img45h"


def test_build_query_and_credit() -> None:
    assert build_query({"title": "T"}, {"heading": "H", "imageHint": "  现场图  "}) == "现场图"
    assert build_query({"title": "T"}, {"heading": "H", "imageHint": ""}) == "T H 现场 照片"
    assert build_credit(
        {"siteName": "新华网", "pageTitle": "标题", "pageUrl": "https://x.com/a"}
    ) == {"text": "图片来源：新华网 —《标题》", "url": "https://x.com/a"}
    assert build_credit({"pageUrl": "https://www.example.com/a"}) == {
        "text": "图片来源：example.com",
        "url": "https://www.example.com/a",
    }


# ---------- 封面纯函数 ----------


def test_strip_md() -> None:
    md = "# 标题\n\n![图](https://x/a.jpg) 正文 [链接](https://a.com) **加粗** `码`\n> 引用"
    assert strip_md(md) == "标题 正文 链接 加粗 码 引用"


def test_pick_materials() -> None:
    illustrations = {
        "sections": [
            {
                "sectionId": "s1",
                "chosenId": "a",
                "candidates": [
                    {"id": "a", "kind": "original", "imageUrl": "https://img/1.jpg"},
                    {"id": "b", "kind": "generated", "imageUrl": "https://img/2.jpg"},
                ],
            },
            {
                "sectionId": "s2",
                "chosenId": "c",
                "candidates": [{"id": "c", "kind": "original", "imageUrl": "/assets/local.jpg"}],
            },
            {
                "sectionId": "s3",
                "chosenId": "d",
                "candidates": [{"id": "d", "kind": "original", "imageUrl": "https://img/3.jpg"}],
            },
            {
                "sectionId": "s4",
                "chosenId": "e",
                "candidates": [{"id": "e", "kind": "original", "imageUrl": "https://img/4.jpg"}],
            },
        ]
    }
    assert pick_materials(illustrations) == [
        "https://img/1.jpg",
        "https://img/3.jpg",
        "https://img/4.jpg",
    ]
    assert pick_materials(None) == []
    research = {
        "images": [
            {"imageUrl": "https://img/r1.jpg"},
            {"imageUrl": "https://img/3.jpg"},
            {"imageUrl": "https://img/r2.jpg"},
        ]
    }
    assert pick_materials(
        {
            "sections": [
                {
                    "chosenId": "a",
                    "candidates": [
                        {"id": "a", "kind": "original", "imageUrl": "https://img/1.jpg"}
                    ],
                }
            ]
        },
        research,
    ) == ["https://img/1.jpg", "https://img/r1.jpg", "https://img/3.jpg"]
    assert pick_materials(None, research) == [
        "https://img/r1.jpg",
        "https://img/3.jpg",
        "https://img/r2.jpg",
    ]


def test_build_prompt_full_and_minimal() -> None:
    style = cover.STYLES["photo"]
    brief = {
        "concept": "创意",
        "subject": "主体",
        "scene": "场景",
        "palette": "冷色",
        "mood": "安静",
        "negative": "人物",
    }
    prompt = build_prompt(brief=brief, style=style, has_ref=True)
    lines = prompt.split("\n")
    assert lines[0] == "设计一张横版文章封面图。"
    assert lines[1] == "视觉创意：创意"
    assert lines[2] == "画面主体：主体"
    assert "构图与环境：场景" in lines
    assert "色调：冷色" in lines
    assert "氛围：安静" in lines
    assert f"风格：{style['hint']}" in lines
    assert any("参考图提供的是文章中的真实画面素材" in x for x in lines)
    assert any(
        x
        == "封面以纯画面表达内容，不叠加标题或文字；主体可以占据画面主要区域，"
        "构图完整、有视觉冲击力，不要在左侧刻意留空。"
        for x in lines
    )
    assert any("画面要基于文章中的具体公司/机构、人物（正文有则用，没有不硬加）、工具和事件" in x for x in lines)
    assert (
        lines[-1]
        == "严格禁止：画面中出现任何文字、字幕、字母、数字、logo、水印、二维码、边框；人物。"
    )

    needs_text = build_prompt(
        brief={"concept": "c", "subject": "s"},
        style=style,
        has_ref=False,
        needs_text=True,
    )
    assert "左上角留出一小块干净、低细节的区域" in needs_text

    minimal = build_prompt(
        brief={"concept": "c", "subject": "s"}, style=cover.STYLES["minimal"], has_ref=False
    )
    assert "构图与环境" not in minimal
    assert "参考图" not in minimal
    assert minimal.endswith("二维码、边框。")

    square = build_prompt(
        brief={"concept": "c", "subject": "s"},
        style=cover.STYLES["minimal"],
        has_ref=False,
        square=True,
    )
    assert square.startswith("设计一张方形（1:1）文章封面图。")
    assert "主体居中、构图饱满，画面不叠加标题文字。" in square


# ---------- 排版小函数 ----------


def test_layout_esc_and_esc_md() -> None:
    assert layout.esc('<a href="x">&</a>') == "&lt;a href=&quot;x&quot;&gt;&amp;&lt;/a&gt;"
    assert layout.esc(None) == ""
    assert layout.esc_md("图[1](x)*_a_") == "图\\[1\\]\\(x\\)\\*\\_a\\_"


def test_collect_used_indexes() -> None:
    article = {
        "sections": [
            {"sourceIndexes": [2, 9], "markdown": "引用 [0] 和 [5]，还有 [1000]"},
            {"sourceIndexes": None, "markdown": "no refs"},
        ]
    }
    assert layout.collect_used_indexes(article, 6) == [0, 2, 5]


def test_layout_unknown_theme_renders_clean_but_keeps_option() -> None:
    article = {"title": "T", "subtitle": "", "sections": [], "words": 0}
    got = layout.run_layout(article, options={"theme": "bogus"})
    assert got["theme"] == "bogus"
    assert "--bg:#ffffff" in got["html"]
    assert layout.run_layout(article)["theme"] == "clean"


# ---------- 资料正文素材 ----------


def test_format_materials_prefers_full_content_and_keeps_indexes() -> None:
    sources = [
        {"title": "占位", "placeholder": True, "content": "不应出现"},
        {
            "title": "来源一",
            "site": "a.com",
            "date": "2026-01-01",
            "snippet": "摘要一",
            "content": "完整正文一",
        },
        {"title": "来源二", "site": "b.com", "snippet": "摘要二", "content": ""},
    ]
    text = format_materials(sources, [1, 2])
    assert "[1] 来源一（a.com | 2026-01-01）\n完整正文一" in text
    assert "摘要一" not in text
    assert "[2] 来源二（b.com）\n（未保存全文，以下仅为检索摘要）\n摘要二" in text
    assert "占位" not in text and "不应出现" not in text


def test_format_materials_skips_placeholders_and_respects_budget() -> None:
    long_text = "甲" * 5000
    sources = [
        {"title": "A", "content": long_text},
        {"title": "B", "content": long_text},
        {"title": "C", "content": long_text},
    ]
    text = format_materials(sources, None, total_chars=600, per_source_chars=250)
    blocks = text.split("\n\n")
    assert len(blocks) == 3
    assert all("正文较长，以下为原文节选" in block for block in blocks)
    assert all(block.count("甲") == 200 for block in blocks)
    assert format_materials([], None) == ""
    assert format_materials([{"title": "空"}], [0]).startswith("[0] 空\n（未抓到正文")


def test_usable_source_indexes_skips_placeholders_and_empty_sources() -> None:
    sources = [
        {"title": "正文", "content": "完整正文"},
        {"title": "仅摘要", "content": "  ", "snippet": "检索摘要"},
        {"title": "空", "content": "", "snippet": ""},
        {"title": "占位", "placeholder": True, "content": "不应使用"},
        "bad",
    ]
    assert usable_source_indexes({"sources": sources}) == [0, 1]
    assert usable_source_indexes({}) == []


def test_usable_source_indexes_skips_duplicate_pages() -> None:
    sources = [
        {"title": "原页", "content": "完整正文", "contentStatus": "ok"},
        {
            "title": "重复页",
            "content": "",
            "snippet": "检索摘要",
            "contentStatus": "duplicate",
            "contentError": "与第 1 篇资料正文相同",
        },
    ]
    assert usable_source_indexes({"sources": sources}) == [0]


def test_format_materials_gives_preferred_sources_more_room_but_keeps_all() -> None:
    sources = [
        {"title": "重点", "content": "甲" * 5000},
        {"title": "普通", "content": "乙" * 5000},
    ]
    text = format_materials(sources, None, total_chars=500, per_source_chars=450, preferred=[0])
    blocks = text.split("\n\n")
    assert len(blocks) == 2
    assert blocks[0].count("甲") == 400
    assert blocks[1].count("乙") == 100
    assert "重点" in blocks[0] and "普通" in blocks[1]

    even = format_materials(sources, None, total_chars=500, per_source_chars=450)
    assert [block.count("甲") + block.count("乙") for block in even.split("\n\n")] == [250, 250]

def test_wechat_html_uses_inline_styles_and_contents() -> None:
    from app.pipeline.layout import render_wechat_html

    article = {
        "title": "标题",
        "subtitle": "副标题",
        "intro": "导语 [1]。",
        "sections": [
            {"id": "s1", "markdown": "## 第一章\n\n正文一。"},
            {"id": "s2", "markdown": "## 第二章\n\n正文二。"},
        ],
    }
    illustrations = {
        "sections": [
            {
                "sectionId": "s1",
                "chosenId": "img1",
                "candidates": [
                    {
                        "id": "img1",
                        "kind": "original",
                        "imageUrl": "https://img/a.jpg",
                        "caption": "图注",
                    }
                ],
            }
        ]
    }
    research = {"sources": [{"title": "来源", "url": "https://s/1", "site": "s.com"}]}
    html = render_wechat_html(
        article,
        illustrations,
        research,
        {"imageUrl": "https://img/cover.jpg"},
        {
            "theme": "qinglan",
            "showContents": True,
            "showSources": True,
            "showCredits": True,
            "showFollow": True,
        },
    )
    assert "<style" not in html and "class=" not in html
    assert "<h1" not in html and "<h2" not in html
    assert ">标题<" not in html
    assert "var(--" not in html and "color-mix" not in html
    assert "本文看点" in html
    assert "第一章" in html and "第二章" in html
    assert "https://img/a.jpg" in html and "https://img/cover.jpg" in html
    assert "参考资料" in html and "关注公众号" in html
    assert "【" not in html
    # 保留青蓝古金主题的标志性样式，而不是只剩基础排版
    assert "“</span>副标题" in html
    assert "border-right:1px solid #287D9C" in html
    assert "图1｜" in html
    assert "border-top:1px dashed #B59A68" in html
    assert "background-color:#287D9C;color:#FFFFFF" in html
    assert "background-color:#F0F7FA" in html


# ---------- P0：硬信息清单、标题/正文规则与可读引用 ----------

def test_format_hard_info_lists_hard_facts_and_primary_links() -> None:
    from app.pipeline.materials import format_hard_info

    digest = {
        "hardFacts": [
            {"kind": "基准成绩", "point": "Elo 1165，AA v2.1 均分 1150.3", "sourceIndex": 0},
            {"kind": "许可", "point": "禁止未授权商用"},
        ],
        "primaryLinks": [
            {"label": "GitHub", "url": "https://github.com/example/repo"},
            {"label": "坏链接", "url": "javascript:alert(1)"},
        ],
    }
    text = format_hard_info(digest)
    assert "[基准成绩] Elo 1165，AA v2.1 均分 1150.3（资料[0]）" in text
    assert "[许可] 禁止未授权商用" in text
    assert "GitHub：https://github.com/example/repo" in text
    assert "javascript" not in text
    assert format_hard_info(None) == ""


def test_research_cleans_hard_facts_and_primary_links() -> None:
    from app.pipeline import research

    facts = research._clean_hard_facts(
        [
            {"kind": "规格", "point": " 482B 参数，27B 激活 ", "sourceIndex": True},
            {"kind": "", "point": ""},
            "bad",
        ]
    )
    assert facts == [{"kind": "规格", "point": "482B 参数，27B 激活"}]
    links = research._clean_primary_links(
        [
            {"label": "官方公告", "url": "https://example.com/a"},
            {"label": "重复", "url": "https://example.com/a"},
            {"label": "坏", "url": "ftp://x"},
        ]
    )
    assert links == [{"label": "官方公告", "url": "https://example.com/a"}]


def test_outline_detects_missing_hard_info_and_prompt_mentions_coverage() -> None:
    from app.pipeline import outline

    digest = {
        "hardFacts": [
            {"kind": "基准成绩", "point": "Elo 1165，AA v2.1 均分 1150.3"},
            {"kind": "生态合作", "point": "接入 vLLM、SGLang 与硅基流动"},
        ]
    }
    missing = outline._missing_hard_info(
        digest,
        {"sections": [{"heading": "事件", "summary": "讲清开源", "points": ["放出代码"]}]},
    )
    assert len(missing) == 2

    covered = outline._missing_hard_info(
        digest,
        {
            "sections": [
                {
                    "heading": "成绩与合作",
                    "summary": "Elo 1165 与 1150.3 均分",
                    "points": ["接入 vLLM、SGLang 与硅基流动"],
                }
            ]
        },
    )
    assert covered == []

    prompt = outline.build_outline_prompt(
        "选题", {"sources": [], "digest": digest}, {"words": 2000}
    )
    assert "资料包硬信息清单" in prompt
    assert "Elo 1165" in prompt
    assert "硬信息覆盖检查" in outline.SYSTEM
    assert "标题必须和核心判断一致" in outline.SYSTEM


def test_content_prompt_includes_hard_info_and_density_rules() -> None:
    from app.pipeline import content

    digest = {"hardFacts": [{"kind": "规格", "point": "482B 参数，27B 激活"}]}
    prompt, _ = content.build_content_prompt(
        {
            "title": "T",
            "angle": "A",
            "audience": "读者",
            "targetWords": 2000,
            "sections": [{"id": "s1", "heading": "一"}],
        },
        {"sources": [{"title": "s", "content": "正文"}], "digest": digest},
    )
    assert "482B 参数，27B 激活" in prompt
    assert "信息密度要高" in content.FULL_SYSTEM
    assert "开头前 150 字" in content.FULL_SYSTEM


def test_layout_readable_citations_and_primary_links() -> None:
    from app.pipeline.layout import readable_citations, render_wechat_html

    sources = [
        {"title": "官方公告", "site": "example.com", "url": "https://example.com/a"},
        {"title": "第二篇", "site": "news.cn", "url": "https://news.cn/b"},
    ]
    text = readable_citations("结论 [0][1]，再看 [0]。(链接见 [文档](https://x))", sources)
    assert "（据 example.com、news.cn）" in text
    assert "（据 example.com）" in text
    assert "[文档](https://x)" in text
    assert "[0]" not in text

    article = {
        "title": "T",
        "intro": "导语 [0]。",
        "sections": [{"id": "s1", "markdown": "## 一\n\n正文 [1]。"}],
    }
    research = {
        "sources": sources,
        "digest": {
            "primaryLinks": [
                {"label": "GitHub", "url": "https://github.com/x/y"},
                {"label": "重复", "url": "https://example.com/a"},
            ]
        },
    }
    html = render_wechat_html(article, None, research, None, {"showSources": True})
    assert "[0]" not in html and "[1]" not in html
    assert "（据 example.com）" in html and "（据 news.cn）" in html
    assert "GitHub" in html and "https://github.com/x/y" in html
    assert "重复" not in html


# ---------- 文章类型 ----------


def test_article_types_api_and_normalization() -> None:
    from app.pipeline.article_types import (
        ARTICLE_TYPES,
        article_type_label,
        article_types_api,
        normalize_article_type,
    )

    items = article_types_api()
    assert items[0]["key"] == "auto"
    for key in ("hotspot", "investigative", "announcement", "explainer", "opinion"):
        assert any(item["key"] == key for item in items)
        assert key in ARTICLE_TYPES
    assert normalize_article_type("HOTSPOT") == "hotspot"
    assert normalize_article_type("unknown") == "auto"
    assert normalize_article_type(None) == "auto"
    assert article_type_label("investigative") == "调查报道"


def test_outline_prompts_differ_by_article_type() -> None:
    from app.pipeline import outline

    hotspot = outline.build_outline_prompt(
        "选题", None, {"words": 2000, "articleType": "hotspot"}
    )
    assert "热点快讯" in hotspot
    assert "调查报道" not in hotspot
    assert "第一句" in outline.system_prompt("hotspot")
    assert "证据链" in outline.system_prompt("investigative")
    assert "热点快讯" not in outline.system_prompt("investigative")

    investigation = outline.build_outline_prompt(
        "选题", None, {"words": 2000, "articleType": "investigative"}
    )
    assert "调查报道" in investigation

    system_hotspot = outline.system_prompt("hotspot")
    assert "热点快讯" in system_hotspot
    assert "调查报道" not in system_hotspot
    system_auto = outline.system_prompt("auto")
    assert "调查报道" in system_auto and "热点快讯" in system_auto
    assert "articleType" in outline.SYSTEM


async def test_run_outline_resolves_article_type(monkeypatch: pytest.MonkeyPatch) -> None:
    from pathlib import Path

    from app.pipeline import outline
    from app.providers.llm import Completion

    async def fake(role: str, **kwargs):
        return (
            {
                "articleType": "hotspot",
                "title": "标题",
                "sections": [{"heading": "一", "wordBudget": 800}],
            },
            Completion(text=""),
        )

    monkeypatch.setattr(outline, "complete_json", fake)
    auto = await outline.run_outline("选题", None, {"articleType": "auto"})
    assert auto["articleType"] == "hotspot"

    forced = await outline.run_outline("选题", None, {"articleType": "announcement"})
    assert forced["articleType"] == "announcement"

    missing = await outline.run_outline("选题", None, {"articleType": "auto"})
    assert missing["articleType"] in {"hotspot", "investigative", "announcement", "explainer", "opinion"}
    assert isinstance(Path(__file__).name, str)


async def test_normalize_outline_keeps_article_type() -> None:
    from app.pipeline import outline

    kept = await outline.normalize_outline(
        {"articleType": "investigative", "sections": [{"heading": "一"}]}
    )
    assert kept["articleType"] == "investigative"
    fallback = await outline.normalize_outline({"articleType": "bogus", "sections": [{"heading": "一"}]})
    assert fallback["articleType"] == "explainer"


def test_content_system_and_prompt_include_type_rules() -> None:
    from app.pipeline import content

    hotspot_system = content.content_system("hotspot")
    assert "热点快讯" in hotspot_system
    assert "第一句" in hotspot_system
    assert content.content_system("investigative") != hotspot_system

    prompt, _ = content.build_content_prompt(
        {
            "title": "T",
            "articleType": "announcement",
            "targetWords": 2000,
            "sections": [{"id": "s1", "heading": "一"}],
        },
        {},
    )
    assert "官方公告解读" in prompt


def test_cover_text_mode_and_overlay_policy() -> None:
    from app.pipeline.cover import _overlay_text

    assert cover.cover_settings({})["textMode"] == "auto"
    assert cover.cover_settings({"textMode": "bogus"})["textMode"] == "auto"
    assert cover.cover_settings({"textMode": "title"})["textMode"] == "title"

    article = {"title": "文章标题"}
    brief = {"needsText": False, "keyInfo": "成本下降 40%"}
    # auto 默认纯图；模型判断需要文字时才只叠加关键信息，不叠标题
    assert _overlay_text(cover.cover_settings({}), brief, article) == ("", "")
    assert _overlay_text(
        cover.cover_settings({}), {"needsText": True, "keyInfo": "成本下降 40%"}, article
    ) == ("", "成本下降 40%")
    assert _overlay_text(
        cover.cover_settings({"textMode": "none"}), {"needsText": True, "keyInfo": "K"}, article
    ) == ("", "")
    assert _overlay_text(
        cover.cover_settings({"textMode": "keyInfo"}), brief, article
    ) == ("", "成本下降 40%")
    assert _overlay_text(
        cover.cover_settings({"textMode": "title"}), brief, article
    ) == ("文章标题", "成本下降 40%")

    # auto 下以视觉模型看图判断为准，并可微调关键信息
    judge_need = {"needsText": True, "keyInfo": "裁员 2000 人"}
    judge_no = {"needsText": False, "keyInfo": "成本下降 40%"}
    assert _overlay_text(cover.cover_settings({}), brief, article, judge_need) == (
        "",
        "裁员 2000 人",
    )
    assert _overlay_text(
        cover.cover_settings({}), {"needsText": True, "keyInfo": "K"}, article, judge_no
    ) == ("", "")
    # 审核结果缺 keyInfo 时退回文本创意里的 keyInfo
    assert _overlay_text(
        cover.cover_settings({}), brief, article, {"needsText": True, "keyInfo": ""}
    ) == ("", "成本下降 40%")


async def test_judge_cover_parses_and_falls_back(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake_ok(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        assert role == "vision"
        assert kwargs["images"] == ["https://cdn/c.png"]
        return (
            {
                "attractive": 8,
                "eyeCatching": "7",
                "matchContent": 9,
                "needsText": True,
                "textTheme": "FRESH",
                "keyInfo": "  关键信息  ",
                "reason": "清晰",
            },
            Completion(text=""),
        )

    monkeypatch.setattr(cover, "complete_json", fake_ok)
    res = await cover.judge_cover({"title": "T"}, {"concept": "C"}, "https://cdn/c.png")
    assert res == {
        "attractive": 8,
        "eyeCatching": 7,
        "matchContent": 9,
        "needsText": True,
        "textTheme": "fresh",
        "keyInfo": "关键信息",
        "reason": "清晰",
    }

    async def fake_bad(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        return {"needsText": "yes", "textTheme": "neon", "keyInfo": None}, Completion(text="")

    monkeypatch.setattr(cover, "complete_json", fake_bad)
    res = await cover.judge_cover({"title": "T"}, {}, "https://cdn/c.png")
    assert res["needsText"] is False
    assert res["textTheme"] == ""
    assert res["keyInfo"] == ""

    async def fake_err(role: str, **kwargs: Any) -> tuple[Any, Completion]:
        raise RuntimeError("vision down")

    monkeypatch.setattr(cover, "complete_json", fake_err)
    res = await cover.judge_cover({"title": "T"}, {}, "https://cdn/c.png")
    assert res["needsText"] is False
    assert res["error"] == "vision down"
