"""第 2 步：资料 → 大纲（可编辑）。

大纲结构刻意做得扁平简单，方便前端直接编辑、增删、拖动排序。
"""

from __future__ import annotations

import math
from typing import Any

from app.pipeline.common import js_num_out, js_number, js_number_or, js_round
from app.providers.llm import complete_json

SYSTEM = """你是资深内容主编。基于给定的选题和资料包，产出一份可直接开写的文章大纲。
只返回 JSON：
{
  "title": "文章标题",
  "subtitle": "副标题/导语一句话",
  "angle": "本文的核心切入角度",
  "audience": "目标读者",
  "tone": "语言风格",
  "sections": [
    {
      "heading": "章节标题",
      "summary": "这一节要讲清楚什么，2-3 句",
      "points": ["要点1", "要点2"],
      "sourceIndexes": [0, 2],
      "imageHint": "这一节适合配什么图（具体描述画面主体，用于后续检索原图）",
      "wordBudget": 400
    }
  ]
}
要求：
1. 章节数 4-7 个，逻辑递进，不要平铺罗列。
2. sourceIndexes 引用资料包里的编号，标明该节依据哪些资料。
3. imageHint 要具体到可检索的画面主体（如"黄仁勋在 GTC 发布会舞台上手持新芯片"），不要写"相关配图"这类空话。
4. wordBudget 是该节建议字数，全文加起来接近用户要求的总字数。"""

DEFAULT_STYLE = "专业、克制、有信息密度"


def _material_block(research: dict[str, Any] | None) -> str:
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
            rows.append(f"  - {f.get('point')}（来源 [{idx_text}]）")
        parts.append("关键事实：\n" + "\n".join(rows))
    quotes = d.get("quotes") or []
    if quotes:
        rows = [f"  - {q.get('speaker') or '佚名'}：「{q.get('text')}」" for q in quotes]
        parts.append("可用引述：\n" + "\n".join(rows))
    sources = research.get("sources") or []
    if sources:
        rows = [f"  [{i}] {s.get('title')} — {s.get('site')}" for i, s in enumerate(sources)]
        parts.append("资料清单：\n" + "\n".join(rows))
    gaps = d.get("gaps") or []
    if gaps:
        parts.append(f"资料缺口：{'；'.join(str(g) for g in gaps)}")

    return "\n\n".join(parts)


async def run_outline(
    topic: str,
    research: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requirements = requirements or {}
    words = js_number_or(requirements.get("words"), 2000)
    style = requirements.get("style") or DEFAULT_STYLE

    material_block = _material_block(research)
    prompt = (
        f"选题：{topic}\n"
        f"目标字数：约 {js_num_out(words)} 字\n"
        f"语言风格：{style}"
        f"{f'\n额外要求：{requirements.get("extra")}' if requirements.get('extra') else ''}"
        f"\n\n"
        f"{material_block or '（暂无资料，请基于选题本身给出合理大纲）'}"
    )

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
