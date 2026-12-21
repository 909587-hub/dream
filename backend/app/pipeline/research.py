"""第 1 步：选题 → 搜集资料。

先把选题拆成多个检索角度，并发搜索，再让模型把资料归并成结构化要点。
"""

from __future__ import annotations

import asyncio
import re
from typing import Any

from app.pipeline.common import noop, report
from app.providers.llm import complete_json
from app.providers.search import search

ANGLE_SYSTEM = """你是资料调研策划。把用户的选题拆成 4-6 个互补的检索角度，覆盖：事实与数据、最新进展、不同立场、背景脉络、影响与争议。
只返回 JSON：{"angles":["检索词1","检索词2"]}
检索词要像真人搜索那样具体，可带时间限定，不要太长。"""

DIGEST_SYSTEM = """你是资料整理编辑。根据给定的检索结果，为选题整理一份写作资料包。
只返回 JSON：
{
  "summary": "300字以内的选题全景概述",
  "angles": ["建议的切入角度1", "角度2", "角度3"],
  "facts": [{"point":"一条关键事实或数据","sourceIndex":0}],
  "quotes": [{"text":"值得引用的原话或权威表态","speaker":"说话人","sourceIndex":0}],
  "gaps": ["资料中仍缺失、写作时需注意的信息"]
}
硬性要求：
1. facts 的每一条都必须来自给定资料，sourceIndex 是资料编号，不得编造数据。
2. 资料里没有的信息，宁可写进 gaps，也不要凭记忆补充。
3. facts 至少 6 条（资料充足时），quotes 可以为空数组。"""


async def _safe_search(query: str) -> dict[str, Any] | None:
    try:
        return await search(query, limit=8, intent="research")
    except Exception:  # noqa: BLE001 — 单个角度失败不影响整体
        return None


async def run_research(topic: str, notes: str = "", on_progress: Any = noop) -> dict[str, Any]:
    await report(on_progress, {"stage": "angles", "message": "正在拆解检索角度…"})

    angles: list[str] = []
    try:
        data, _comp = await complete_json(
            "outline",
            system=ANGLE_SYSTEM,
            prompt=f"选题：{topic}{f'\n补充要求：{notes}' if notes else ''}",
        )
        raw_angles = data.get("angles") or [] if isinstance(data, dict) else []
        if not isinstance(raw_angles, list):
            raw_angles = []
        angles = [a for a in raw_angles if isinstance(a, str) and a.strip()][:6]
    except Exception:  # noqa: BLE001 — 与旧版一致，失败走默认角度
        angles = []
    if not angles:
        angles = [topic, f"{topic} 最新进展", f"{topic} 影响 分析"]

    await report(
        on_progress,
        {
            "stage": "search",
            "message": f"正在检索 {len(angles)} 个角度…",
            "angles": angles,
        },
    )

    results = await asyncio.gather(*(_safe_search(q) for q in angles))

    # 按 URL 去重，保留首次出现顺序
    sources: list[dict[str, Any]] = []
    seen: set[str] = set()
    degraded = False
    notes_out: dict[str, None] = {}

    for i, res in enumerate(results):
        if not res:
            continue
        if res.get("degraded"):
            degraded = True
        if res.get("note"):
            notes_out.setdefault(str(res["note"]), None)
        for h in res.get("hits") or []:
            url = h.get("url") or ""
            key = re.sub(r"[#?].*$", "", url)
            if key in seen:
                continue
            seen.add(key)
            sources.append({**h, "angle": angles[i], "index": len(sources)})

    if not sources:
        return {
            "topic": topic,
            "angles": angles,
            "sources": [],
            "digest": None,
            "degraded": True,
            "note": "；".join(notes_out) or "所有检索角度均未返回结果",
        }

    await report(
        on_progress,
        {"stage": "digest", "message": f"已获取 {len(sources)} 条资料，正在归纳要点…"},
    )

    source_block = "\n\n".join(
        f"[{i}] {s.get('title')}\n"
        f"    站点：{s.get('site')}{f' | {s.get("date")}' if s.get('date') else ''}\n"
        f"    链接：{s.get('url')}\n"
        f"    摘要：{s.get('snippet')}"
        for i, s in enumerate(sources)
    )

    digest: dict[str, Any]
    try:
        data, _comp = await complete_json(
            "outline",
            system=DIGEST_SYSTEM,
            prompt=(
                f"选题：{topic}{f'\n补充要求：{notes}' if notes else ''}"
                f"\n\n检索结果：\n{source_block}"
            ),
        )
        data = data if isinstance(data, dict) else {}
        digest = {
            "summary": data.get("summary") or "",
            "angles": data.get("angles") or [],
            "facts": [
                f for f in (data.get("facts") or []) if isinstance(f, dict) and f.get("point")
            ],
            "quotes": [
                q for q in (data.get("quotes") or []) if isinstance(q, dict) and q.get("text")
            ],
            "gaps": data.get("gaps") or [],
        }
    except Exception as e:  # noqa: BLE001 — 归纳失败也给一个可用的 digest
        digest = {
            "summary": "",
            "angles": [],
            "facts": [],
            "quotes": [],
            "gaps": [f"资料归纳失败：{e}"],
        }

    return {
        "topic": topic,
        "angles": angles,
        "sources": sources,
        "digest": digest,
        "degraded": degraded,
        "note": "；".join(notes_out),
    }
