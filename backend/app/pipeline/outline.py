"""第 2 步：资料 → 大纲（可编辑）。

大纲结构刻意做得扁平简单，方便前端直接编辑、增删、拖动排序。
"""

from __future__ import annotations

import math
from typing import Any

from app.pipeline.author import author_context
from app.pipeline.common import js_num_out, js_number, js_number_or, js_round
from app.providers.llm import complete_json

SYSTEM = """你是公众号主编，先根据原始选题、备注、读者和作者角色确定文章体裁和主线。写给公众号读者的文章要围绕事情本身、来龙去脉、背后原因和读者收获展开，不是资料汇编、新闻通稿或调研报告。资料包只是可取舍的素材，不是文章目录。除非明确要求科普，不按“定义、原理、应用、展望”铺陈。
事件解读写清发生了什么、为什么发生、影响和各方反应；观点评论围绕一个可讨论的判断展开，也考虑反例。不要为了制造冲突预设事实。
只返回 JSON：
{
  "title": "文章标题（有信息量、有点击欲，但不夸张、不做标题党）",
  "subtitle": "副标题/导语一句话",
  "angle": "用一两句概括贯穿全文的主线与判断（读者读完能记住什么），不写资料核查计划",
  "audience": "目标读者",
  "tone": "语言风格",
  "sections": [
    {
      "heading": "章节标题（简洁、好读，可带一点观点或悬念）",
      "summary": "本节写作目的、核心判断、承接关系，不要列资料摘要",
      "points": ["关键事实、细节或场景", "它意味着什么、为什么重要"],
      "sourceIndexes": [0, 2],
      "imageHint": "这一节适合配什么图（具体描述画面主体，用于后续检索原图）",
      "wordBudget": 400
    }
  ]
}
要求：
1. 根据选题、素材和目标篇幅决定章节数，不套固定模板，不按“背景-现状-问题-建议”之类公文结构铺陈。每节推进一个新的信息或观点，合并相近内容；简单选题可以只有一节，复杂选题充分展开。前言单独写，不列入 sections，不为凑数添加背景或总结章节。
2. sourceIndexes 只标记对写这节有帮助的素材编号，通常0至2条，允许留空；它供配图和溯源参考，不是写作任务，不要为了引用而安排章节。资料缺口只供编辑内部排除不可靠内容，不要写进章节，也不要当成文章主线。热点只做引子，重点写事情本身及其影响，不逐条考证。
3. imageHint 要具体到可检索的画面主体（如"黄仁勋在 GTC 发布会舞台上手持新芯片"），不要写"相关配图"这类空话。
4. wordBudget 按内容重要性分配，为前言预留少量篇幅，全文接近用户要求的总字数。"""

DEFAULT_STYLE = "专业、克制、有信息密度"


def _digest_block(research: dict[str, Any] | None) -> str:
    research = research or {}
    d = research.get("digest") or {}
    parts: list[str] = []

    if d.get("summary"):
        parts.append(f"资料概述：{d['summary']}")
    facts = d.get("facts") or []
    if facts:
        rows = []
        for f in facts:
            idx = f.get("sourceIndex")
            idx_text = "?" if idx is None else str(idx)
            rows.append(f"  - {f.get('kind', '')}{f.get('point')}（来源 [{idx_text}]）")
        parts.append("关键事实：\n" + "\n".join(rows))
    quotes = d.get("quotes") or []
    if quotes:
        rows = [f"  - {q.get('speaker') or '佚名'}：「{q.get('text')}」" for q in quotes]
        parts.append("可用引述：\n" + "\n".join(rows))
    return "\n\n".join(parts)


def _material_block(research: dict[str, Any] | None) -> str:
    research = research or {}
    parts = [part for part in (_digest_block(research),) if part]
    sources = research.get("sources") or []
    if sources:
        rows = [f"  [{i}] {s.get('title')} — {s.get('site')}" for i, s in enumerate(sources)]
        parts.append("资料清单：\n" + "\n".join(rows))

    return "\n\n".join(parts)


def build_outline_prompt(
    topic: str,
    research: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
) -> str:
    requirements = requirements or {}
    words = js_number_or(requirements.get("words"), 2000)
    style = requirements.get("style") or DEFAULT_STYLE

    brief = (research or {}).get("brief")
    if brief:
        source_rows = "\n".join(
            f"[{index}] {source.get('title')} — {str(source.get('snippet') or '')[:160]}"
            for index, source in enumerate((research or {}).get("sources") or [])
            if not source.get("placeholder")
        )
        digest_block = _digest_block(research)
        if source_rows:
            digest_block = f"{digest_block}\n\n资料清单：\n{source_rows}".strip()
        material_block = digest_block
    else:
        material_block = _material_block(research)
    prompt = (
        f"选题：{topic}\n"
        f"目标字数：约 {js_num_out(words)} 字\n"
        f"语言风格：{style}"
        f"{f'\n选题备注：{requirements.get("notes")}' if requirements.get('notes') else ''}"
        f"{f'\n额外要求：{requirements.get("extra")}' if requirements.get('extra') else ''}"
        f"\n\n"
        f"{material_block or '（暂无资料，请基于选题本身给出合理大纲）'}"
    )

    prompt += author_context(requirements)
    if brief:
        prompt = (
            f"创作方向：{brief}\n先按核心问题规划文章结构，再从下方材料取舍素材。\n{prompt}"
            f"\n全文要回答：{brief.get('question') or brief.get('theme')}。"
            "标题要体现主题和公众号文章气质。若热点只是引子，在前言用一两句带过，不要为梗的出处、人物原话或报道口径单独设节。"
            "每个小标题都应推进主线。材料不足时缩小论断；不要把文章写成资料考证或来源核查。"
        )
    return prompt


async def run_outline(
    topic: str,
    research: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requirements = requirements or {}
    words = js_number_or(requirements.get("words"), 2000)
    style = requirements.get("style") or DEFAULT_STYLE
    prompt = build_outline_prompt(topic, research, requirements)
    data, _comp = await complete_json("outline", system=SYSTEM, prompt=prompt)
    if not isinstance(data, dict):
        data = {}

    raw_sections = data.get("sections") or []
    total_raw = len(raw_sections)
    fallback_budget = js_round(words / max(1, total_raw or 5))

    sections: list[dict[str, Any]] = []
    for i, s in enumerate(raw_sections):
        s = s if isinstance(s, dict) else {}
        word_budget = js_number(s.get("wordBudget"))
        if math.isnan(word_budget) or word_budget == 0:
            word_budget = float(fallback_budget)
        sections.append(
            {
                "id": f"s{i + 1}",
                "heading": s.get("heading") or f"第 {i + 1} 节",
                "summary": s.get("summary") or "",
                "points": s.get("points") if isinstance(s.get("points"), list) else [],
                "sourceIndexes": (
                    s.get("sourceIndexes") if isinstance(s.get("sourceIndexes"), list) else []
                ),
                "imageHint": s.get("imageHint") or "",
                "wordBudget": js_num_out(word_budget),
            }
        )

    return {
        "title": data.get("title") or topic,
        "subtitle": data.get("subtitle") or "",
        "angle": data.get("angle") or "",
        "audience": data.get("audience") or "",
        "tone": data.get("tone") or style,
        "targetWords": js_num_out(words),
        "sections": sections,
    }


def _str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _source_index(v: Any) -> int | float | None:
    n = js_number(v)
    if not math.isfinite(n):
        return None
    return js_num_out(n)


async def normalize_outline(outline: Any) -> dict[str, Any]:  # noqa: RUF029 — 与同步 API 解耦
    """前端编辑后回写时用，补齐缺失字段，保证下游稳定。"""
    outline = outline if isinstance(outline, dict) else {}

    raw_sections = outline.get("sections") or []
    sections: list[dict[str, Any]] = []
    for s in raw_sections:
        if not isinstance(s, dict):
            continue
        heading_raw = s.get("heading")
        if not heading_raw or not _str(heading_raw).strip():
            continue
        i = len(sections)

        if isinstance(s.get("points"), list):
            points_raw = s["points"]
        else:
            points_raw = _str(s.get("points") or "").split("\n")
        points = [p for p in (_str(x).strip() for x in points_raw) if p]

        indexes_raw = s.get("sourceIndexes") or []
        if not isinstance(indexes_raw, list):
            indexes_raw = []
        source_indexes = []
        for x in indexes_raw:
            n = _source_index(x)
            if n is not None:
                source_indexes.append(n)

        sections.append(
            {
                "id": s.get("id") or f"s{i + 1}",
                "heading": _str(heading_raw).strip(),
                "summary": _str(s.get("summary") or "").strip(),
                "points": points,
                "sourceIndexes": source_indexes,
                "imageHint": _str(s.get("imageHint") or "").strip(),
                "wordBudget": js_num_out(js_number_or(s.get("wordBudget"), 400)),
            }
        )

    if not sections:
        raise ValueError("大纲至少需要一个章节")

    target = js_number(outline.get("targetWords"))
    if math.isnan(target) or target == 0:
        target = float(sum(float(s["wordBudget"]) for s in sections))

    return {
        "title": _str(outline.get("title") or "").strip() or "未命名文章",
        "subtitle": _str(outline.get("subtitle") or "").strip(),
        "angle": _str(outline.get("angle") or "").strip(),
        "audience": _str(outline.get("audience") or "").strip(),
        "tone": _str(outline.get("tone") or "").strip(),
        "targetWords": js_num_out(target),
        "sections": sections,
    }
