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
    keywords,
    score_candidate,
)
from app.providers.llm import LLMError, parse_loose_json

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


# ---------- 配图打分 ----------


def test_hash_id_matches_js() -> None:
    assert hash_id("https://example.com/a.jpg") == "imgpmzqx4"
    assert hash_id("中文图片/测试.png") == "img6cu6bk"
    assert hash_id("https://x.com/😀.jpg") == "img15mf5kg"
    assert hash_id("") == "img45h"


def test_keywords() -> None:
    kws = keywords({"heading": "人工智能 芯片", "imageHint": "NVIDIA GPU 发布会"})
    # 与旧版一致：中文关键词先出现，再是英文词
    assert kws == ["人工智能", "芯片", "发布会", "NVIDIA", "GPU"]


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


def test_score_candidate_trusted_large_landscape() -> None:
    im = {
        "score": 40,
        "pageUrl": "https://news.gov.cn/news/1.html",
        "caption": "这是一张很长的图片说明文字",
        "width": 1600,
        "height": 900,
        "pageTitle": "人工智能 新进展",
    }
    section = {"heading": "人工智能", "imageHint": ""}
    # 40 + 60(信任域名 gov.cn) + 40(gov 正则) + 25(图注) + 30(>=1600) + 15(横图) + 10(关键词)
    assert score_candidate(im, section) == 220
    # hostOf 会去掉 www.，所以 www.gov.cn → gov.cn 只吃到信任域名 +60，不吃 gov 正则 +40
    im_www = {**im, "pageUrl": "https://www.gov.cn/news/1.html"}
    assert score_candidate(im_www, section) == 180


def test_score_candidate_portrait_penalty() -> None:
    im = {
        "score": 40,
        "pageUrl": "https://example.com/1.html",
        "caption": "",
        "width": 600,
        "height": 1000,
    }
    assert score_candidate(im, {"heading": "其他", "imageHint": ""}) == 25
    im2 = {
        "score": 0,
        "pageUrl": "https://example.com/1.html",
        "caption": "短",
        "width": 1000,
        "height": 500,
    }
    # 18(>=1000) + 15(横图 2.0) = 33
    assert score_candidate(im2, {"heading": "其他", "imageHint": ""}) == 33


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
    assert lines[-2] == "构图上方或一侧留出干净区域用于叠加标题文字。"
    assert (
        lines[-1]
        == "严格禁止：画面中出现任何文字、字幕、字母、数字、logo、水印、二维码、边框；人物。"
    )

    minimal = build_prompt(
        brief={"concept": "c", "subject": "s"}, style=cover.STYLES["minimal"], has_ref=False
    )
    assert "构图与环境" not in minimal
    assert "参考图" not in minimal
    assert minimal.endswith("二维码、边框。")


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
