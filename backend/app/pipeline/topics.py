"""首页选题推荐：选定行业后实时检索该行业的最新动态，再归纳成可写的选题。

信息来源覆盖权威新闻、官方网站与社交平台三类。
"""

from __future__ import annotations

import asyncio
import math
import re
from datetime import UTC, datetime
from typing import Any

from app.pipeline.common import js_number
from app.providers import llm as llm_provider
from app.providers import search as search_provider


def _query_news(ind: str, ym: str) -> str:
    return f"{ind} 最新动态 新闻 {ym}"


def _query_official(ind: str, ym: str) -> str:
    return f"{ind} 官方网站 公告 发布 最新 {ym}"


def _query_social(ind: str, ym: str) -> str:
    return f"{ind} 微博 知乎 热议 最新 {ym}"


ANGLES: list[dict[str, Any]] = [
    {"key": "news", "label": "权威新闻", "intent": "research", "query": _query_news},
    {"key": "official", "label": "官方网站", "intent": "research", "query": _query_official},
    {"key": "social", "label": "社交平台", "intent": "social", "query": _query_social},
]

TOPIC_SYSTEM = """你是资深公众号选题编辑。根据给定的行业最新检索资料，推荐 5 个适合写成公众号文章的选题（事件解读、观点分析或实用观察）。
只返回 JSON：
{
  "topics": [
    {
      "title": "具体、有信息增量的公众号选题标题（不要空泛，不要问句堆砌）",
      "angle": "建议的切入角度，一句话",
      "reason": "为什么现在值得写：由头、读者关心点、信息增量，1~2 句",
      "keywords": ["关键词1", "关键词2"],
      "sourceIndexes": [0, 3]
    }
  ]
}
硬性要求：
1. 每个选题必须有明确的由头（最新动态、行业事件或读者关心的话题），sourceIndexes 引用给定资料编号，不得编造来源。
2. 优先采用官网/官方公告、权威新闻与社交平台热议中的真实最新动态。
3. 选题之间不要重复，覆盖不同侧面；若资料不足，宁可少给几个。"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def _normalize_topic(raw: Any, source_count: int) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or not raw.get("title"):
        return None
    keywords_raw = raw.get("keywords")
    keywords = [
        str(k).strip()
        for k in (keywords_raw if isinstance(keywords_raw, list) else [])
        if str(k).strip()
    ][:4]
    idx_raw = raw.get("sourceIndexes")
    source_indexes: list[int] = []
    for n in idx_raw if isinstance(idx_raw, list) else []:
        v = js_number(n)
        if math.isfinite(v) and float(v).is_integer() and 0 <= v < source_count:
            source_indexes.append(int(v))
    return {
        "title": str(raw.get("title")).strip(),
        "angle": str(raw.get("angle") or "").strip(),
        "reason": str(raw.get("reason") or "").strip(),
        "keywords": keywords,
        "sourceIndexes": source_indexes,
    }


async def run_topic_suggest(industry: str) -> dict[str, Any]:
    ind = str(industry or "").strip()
    if not ind:
        raise ValueError("请先选择或输入一个行业")

    now = datetime.now().astimezone()
    ym = f"{now.year}年{now.month}月"

    results = await asyncio.gather(
        *(search_provider.search(a["query"](ind, ym), limit=8, intent=a["intent"]) for a in ANGLES),
        return_exceptions=True,
    )

    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    degraded = False
    notes: list[str] = []

    for angle, res in zip(ANGLES, results, strict=False):
        if isinstance(res, BaseException) or not isinstance(res, dict):
            continue
        if res.get("degraded"):
            degraded = True
        note = res.get("note")
        if note and str(note) not in notes:
            notes.append(str(note))
        for h in res.get("hits") or []:
            if not isinstance(h, dict):
                continue
            url = str(h.get("url") or "")
            key = re.sub(r"[#?].*$", "", url)
            if key in seen:
                continue
            seen.add(key)
            sources.append({**h, "category": angle["label"], "index": len(sources)})

    if not sources:
        return {
            "industry": ind,
            "topics": [],
            "sources": [],
            "degraded": True,
            "note": "；".join(notes) or "没有检索到该行业的最新动态",
            "generatedAt": _now_iso(),
        }

    blocks: list[str] = []
    for i, s in enumerate(sources):
        date_part = f" | {s.get('date')}" if s.get("date") else ""
        blocks.append(
            f"[{i}] {s.get('title')}\n"
            f"    来源类型：{s.get('category')} | 站点：{s.get('site')}{date_part}\n"
            f"    链接：{s.get('url')}\n"
            f"    摘要：{s.get('snippet')}"
        )
    source_block = "\n\n".join(blocks)

    topics: list[dict[str, Any]] = []
    note_text = "；".join(notes)
    try:
        data, _comp = await llm_provider.complete_json(
            "outline",
            system=TOPIC_SYSTEM,
            prompt=(
                f"行业：{ind}\n当前时间：{now.year}-{now.month:02d}-{now.day:02d}\n\n"
                f"最新检索资料：\n{source_block}"
            ),
        )
        raw_topics = data.get("topics") if isinstance(data, dict) else []
        for t in raw_topics if isinstance(raw_topics, list) else []:
            norm = _normalize_topic(t, len(sources))
            if norm is not None:
                topics.append(norm)
        topics = topics[:6]
    except Exception as e:  # noqa: BLE001 — 归纳失败时退回资料标题
        note_text = "；".join(x for x in [note_text, f"选题归纳失败：{e}"] if x)

    # 模型归纳失败时，直接用最新资料标题兜底成选题
    if not topics:
        topics = [
            {
                "title": str(s.get("title") or ""),
                "angle": "",
                "reason": str(s.get("snippet") or ""),
                "keywords": [],
                "sourceIndexes": [i],
            }
            for i, s in enumerate(sources[:5])
        ]

    return {
        "industry": ind,
        "topics": topics,
        "sources": sources,
        "degraded": degraded,
        "note": note_text,
        "generatedAt": _now_iso(),
    }
