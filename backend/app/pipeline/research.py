"""第 1 步：选题 → 搜集资料。

先把选题拆成多个检索角度，并发搜索，再让模型把资料归并成结构化要点。
"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any

from app.pipeline.common import noop, report
from app.providers.llm import complete_json
from app.providers.search import search

BRIEF_FIELDS = ("genre", "theme", "hook", "question", "thesis", "audience", "avoid", "takeaway")

BRIEF_SYSTEM = """你是选题编辑，只规划文章，不设计搜索词。先读用户的补充要求，再看标题。明确要求的分析对象和范围不可缩小、替换或扩大。标题中的人物、产品、热点和比喻只是入口，不能推定为分析对象。
若要求分析行业现状，theme 必须保留该行业全称，question、thesis、takeaway 都从行业层面出发，比较多种应用或参与者；不能改成某个工具的工作流、单一案例、人物考证或技术测评。若明确要求聚焦某个细分领域，则尊重该限定。
比喻要联系选题背后的现实变化，不能擅自解释成字面行为。不要假设标题中的观点已经证实。每项一句简洁中文。
只返回 JSON：{"genre":"体裁","theme":"分析对象与范围","hook":"热点引子","question":"核心问题","thesis":"待检验的初步观点","audience":"读者","avoid":"避免方向","takeaway":"读者收获"}。"""


async def preview_brief(topic: str, notes: str) -> dict[str, str]:
    sector = re.search(
        r'(?:分析|解读|探讨|观察|梳理|剖析)(?:一下)?(?:当前|当下|目前)?'
        r'([^，。；\n]{1,30}?(?:行业|产业|市场))(?:的)?(?:现状|趋势|格局|变化|发展)', notes
    )
    if sector:
        scope = sector.group(1).strip()
        metaphor = re.match(r'[「“《]([^」”》]{1,30})[」”》]', topic.strip())
        prompt = (f'用户要求：{notes}\n分析范围：{scope}整体。标题另作引子，不推测标题内容。'
                  '围绕用户指定的行业变化展开，结合多个应用领域。不要自行预设行业降温或停滞。')
        if metaphor:
            prompt += (f'\n引子：{metaphor.group(1)}。核心问题须解释这个说法为何引起共鸣，'
                       '联系行业迭代速度、企业和个人如何权衡当下投入与等待，不能脱离引子写行业概览。')
    else:
        prompt = f'补充要求：{notes}\n原始标题：{topic}'
    plan, _ = await complete_json(
        'outline', system=BRIEF_SYSTEM, prompt=prompt
    )
    if sector and isinstance(plan, dict):
        plan['hook'] = f'从「{topic}」切入，只作引子，转向{scope}整体。'
    if not isinstance(plan, dict) or not all(
        isinstance(plan.get(key), str) and plan[key].strip() for key in BRIEF_FIELDS
    ):
        raise ValueError('创作方向不完整，请重试或手动填写')
    return {key: plan[key].strip()[:800] for key in BRIEF_FIELDS}

ANGLE_SYSTEM = """你是主编兼资料调研策划。先从补充要求理解真正的创作目的，区分热点引子和文章主题，不要按字面解读比喻。
再围绕核心问题设计4-6个互补检索词，至多一组考证引子，其余寻找关键事实、真实案例、数据和反证，检验而非证明初步观点。
只返回 JSON：{"brief":{"genre":"体裁","theme":"真正主题","hook":"切入点","question":"核心问题","thesis":"可修正的初步判断","audience":"目标读者","avoid":"避免方向","takeaway":"读者收获"},"angles":["检索词1","检索词2"]}
检索词要像真人搜索那样具体，可带时间限定，不要太长。"""

DIGEST_SYSTEM = """你是资料整理编辑。根据给定的检索结果，为选题整理一份写作资料包。
只返回 JSON：
{
  "summary": "300字以内的选题全景概述",
  "angles": ["建议的切入角度1", "角度2", "角度3"],
  "facts": [{"point":"一条关键事实或数据","kind":"事实/案例/数据/反证/背景之一","sourceIndex":0}],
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


async def run_research(topic: str, notes: str = "", on_progress: Any = noop,
                       *, confirmed: dict[str, str] | None = None) -> dict[str, Any]:
    await report(on_progress, {"stage": "angles", "message": "正在分析创作意图，规划论据与反例…"})

    angles: list[str] = []
    brief = confirmed or {}
    scope = brief.get('theme') or topic
    system = ANGLE_SYSTEM
    prompt = f"选题：{topic}{f'\n补充要求：{notes}' if notes else ''}"
    if confirmed:
        system = ('只返回 JSON {"angles":["具体检索词"]}。不得改写已确认方向。生成4至6个互补搜索词，'
                  '至少三组直接检验主题与核心问题，覆盖多种场景、案例和反证，至多一组涉及热点引子。')
        prompt = f'当前日期：{date.today()}。已确认的创作方向：{brief}'
    try:
        data, _comp = await complete_json(
            "outline",
            system=system,
            prompt=prompt,
        )
        raw_angles = data.get("angles") or [] if isinstance(data, dict) else []
        if not isinstance(raw_angles, list):
            raw_angles = []
        angles = [a for a in raw_angles if isinstance(a, str) and a.strip()][:6]
        plan = data.get("brief") if isinstance(data, dict) else None
        if not confirmed and isinstance(plan, dict):
            brief = {key: plan[key].strip()[:800] for key in BRIEF_FIELDS
                     if isinstance(plan.get(key), str) and plan[key].strip()}
    except Exception:  # noqa: BLE001 — 与旧版一致，失败走默认角度
        angles = []
    if not angles:
        angles = [scope, f"{scope} 最新进展", f"{scope} 影响 分析"]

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
            "brief": brief,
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
                f"选题：{scope}{f'\n补充要求：{notes}' if notes and not confirmed else ''}"
                + (f"\n创作方向（观点待检验）：{brief}" if brief else "")
                + f"\n\n检索结果：\n{source_block}"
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
        "brief": brief,
        "topic": topic,
        "angles": angles,
        "sources": sources,
        "digest": digest,
        "degraded": degraded,
        "note": "；".join(notes_out),
    }
