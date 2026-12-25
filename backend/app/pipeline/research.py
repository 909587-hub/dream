"""第 1 步：选题 → 搜集资料。

先把选题拆成多个检索角度，并发搜索，再让模型把资料归并成结构化要点。
"""

from __future__ import annotations

import asyncio
import re
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from app.model_config import get_config
from app.pipeline.common import noop, report
from app.pipeline.illustrate import build_credit, hash_id
from app.providers.image import ext_for_content_type, save_asset_bytes
from app.providers.llm import complete_json
from app.providers.scrape import fetch_image, fetch_page, host_of
from app.providers.search import search

MAX_RESEARCH_IMAGES = 20
IMAGES_PER_PAGE = 4
FETCH_CONCURRENCY = 6
IMAGE_CONCURRENCY = 4
DIGEST_CONTENT_CHARS = 1500
DIGEST_TOTAL_CHARS = 24000

BRIEF_FIELDS = (
    "genre",
    "theme",
    "hook",
    "question",
    "thesis",
    "counter",
    "audience",
    "avoid",
    "takeaway",
)

BRIEF_SYSTEM = """你是公众号主编，只规划文章，不设计搜索词。先读用户的补充要求，再看标题。公众号文章写事情本身、来龙去脉、背后原因和对读者的意义，不做资料核查或新闻调研。明确要求的分析对象和范围不可缩小、替换或扩大。标题中的人物、产品、热点和比喻只是入口，不能推定为分析对象。
若标题是“某人称/宣布/曝出”这类新闻由头，文章核心应是这件事是什么、为什么发生、各方反应和对读者意味着什么；不要把文章写成“这个说法是否属实、来源是否可靠”的求证稿。事实核验是编辑流程，不是文章主线。若明确要求聚焦某个细分领域，则尊重该限定。
若要求分析行业现状，theme 必须保留该行业全称，question、thesis、takeaway 都从行业层面出发，比较多种应用或参与者；不能改成某个工具的工作流、单一案例、人物考证或技术测评。
比喻要联系选题背后的现实变化，不能擅自解释成字面行为。每项一句简洁中文。
只返回 JSON：{"genre":"体裁（默认公众号文章，如事件解读/观点分析/行业观察）","theme":"文章主题与范围","hook":"切入的引子或场景","question":"读者真正关心的问题","thesis":"文章主线判断","counter":"反方观点或需要回应的不同看法","audience":"目标读者","avoid":"避免方向","takeaway":"读者收获"}。"""


def build_brief_prompt(topic: str, notes: str) -> tuple[str, str | None]:
    """返回（提交给模型的用户提示词，行业分析范围）。选题规划与 Skill 预览共用。"""
    sector = re.search(
        r"(?:分析|解读|探讨|观察|梳理|剖析)(?:一下)?(?:当前|当下|目前)?"
        r"([^，。；\n]{1,30}?(?:行业|产业|市场))(?:的)?(?:现状|趋势|格局|变化|发展)",
        notes,
    )
    if sector:
        scope = sector.group(1).strip()
        metaphor = re.match(r"[「“《]([^」”》]{1,30})[」”》]", topic.strip())
        prompt = (
            f"用户要求：{notes}\n分析范围：{scope}整体。标题另作引子，不推测标题内容。"
            "围绕用户指定的行业变化展开，结合多个应用领域。不要自行预设行业降温或停滞。"
        )
        if metaphor:
            prompt += (
                f"\n引子：{metaphor.group(1)}。核心问题须解释这个说法为何引起共鸣，"
                "联系行业迭代速度、企业和个人如何权衡当下投入与等待，不能脱离引子写行业概览。"
            )
        return prompt, scope
    return (
        f"补充要求：{notes}\n原始标题：{topic}。按公众号文章来规划：重点是事情本身、来龙去脉和读者收获，不是资料核查。",
        None,
    )


async def preview_brief(topic: str, notes: str) -> dict[str, str]:
    prompt, scope = build_brief_prompt(topic, notes)
    plan, _ = await complete_json("outline", system=BRIEF_SYSTEM, prompt=prompt)
    if scope and isinstance(plan, dict):
        plan["hook"] = f"从「{topic}」切入，只作引子，转向{scope}整体。"
    if not isinstance(plan, dict) or not all(
        isinstance(plan.get(key), str) and plan[key].strip() for key in BRIEF_FIELDS
    ):
        raise ValueError("创作方向不完整，请重试或手动填写")
    return {key: plan[key].strip()[:800] for key in BRIEF_FIELDS}


ANGLE_SYSTEM = """你是公众号内容编辑。先从补充要求理解真正的创作目的，区分热点引子和文章主题，不要按字面解读比喻。
再围绕核心问题设计4-6个互补检索词：优先查清事情本身的最新进展、关键细节、背景原因、当事方或相关人物的说法、对读者的影响和典型案例，可包含不同观点或反证；最多一组用于核实有争议的说法，不要把整组检索变成来源核查。
只返回 JSON：{"brief":{"genre":"体裁","theme":"真正主题","hook":"切入点","question":"核心问题","thesis":"文章主线判断","counter":"反方观点或需要回应的不同看法","audience":"目标读者","avoid":"避免方向","takeaway":"读者收获"},"angles":["检索词1","检索词2"]}
检索词要像真人搜索那样具体，可带时间限定，不要太长。"""

DIGEST_SYSTEM = """你是公众号内容编辑。根据给定的检索结果，为选题整理一份写作素材包，不是核查报告。
只返回 JSON：
{
  "summary": "300字以内的选题全景概述：事情是什么、为什么发生、对读者意味着什么",
  "angles": ["建议的切入角度1", "角度2", "角度3"],
  "facts": [{"point":"一条可写进文章的细节、事件、案例、数据或背景","kind":"事件/细节/案例/数据/背景/观点/反证之一","sourceIndex":0}],
  "quotes": [{"text":"值得引用的原话或表态","speaker":"说话人","sourceIndex":0}],
  "gaps": ["资料中仍缺失的信息（仅编辑内部参考，不写进文章）"]
}
硬性要求：
1. facts 的每一条都必须来自给定资料，sourceIndex 是资料编号，不得编造数据。
2. 资料里没有的具体信息，宁可写进 gaps，也不要凭记忆补充。
3. 优先提取能讲清事情本身和读者关心点的素材：关键进展、具体细节、背景原因、影响、案例和不同观点；facts 至少 5 条（资料充足时），quotes 可以为空数组。"""


CONFIRMED_ANGLE_SYSTEM = (
    '只返回 JSON {"angles":["具体检索词"]}。不得改写已确认方向。生成4至6个互补搜索词，'
    "重点覆盖事情本身、背景原因、人物说法、影响与案例，可包含不同观点或反证；"
    "至多一组用于核实争议说法，不要把检索变成来源核查。"
)


BRIEF_LABELS = {
    "genre": "体裁",
    "theme": "真正主题",
    "hook": "切入点",
    "question": "核心问题",
    "thesis": "文章主线判断",
    "counter": "反方观点",
    "audience": "目标读者",
    "avoid": "避免方向",
    "takeaway": "读者收获",
}


def format_brief(brief: dict[str, str] | None) -> str:
    """把创作方向排成可读的条目，避免把 Python 字典原样塞进提示词。"""
    if not brief:
        return ""
    lines = [f"- {label}：{brief[key]}" for key, label in BRIEF_LABELS.items() if brief.get(key)]
    for key, value in brief.items():
        if key not in BRIEF_LABELS and value:
            lines.append(f"- {key}：{value}")
    return "\n".join(lines)


def build_angle_prompt(
    topic: str, notes: str = "", confirmed: dict[str, str] | None = None
) -> tuple[str, str]:
    """返回（system 提示词，用户提示词）。"""
    if confirmed:
        return (
            CONFIRMED_ANGLE_SYSTEM,
            f"当前日期：{date.today()}。已确认的创作方向：\n{format_brief(confirmed)}",
        )
    return ANGLE_SYSTEM, f"选题：{topic}{f'\n补充要求：{notes}' if notes else ''}"


TRACKING_QUERY_KEYS = {
    "spm",
    "from",
    "source",
    "ref",
    "referrer",
    "fbclid",
    "gclid",
    "yclid",
    "mc_cid",
    "mc_eid",
    "share",
    "share_token",
}


def canonical_url_key(url: str) -> str:
    """用于去重的 URL 归一化：忽略协议、www、默认端口、锚点、末尾斜杠与跟踪参数。

    保留有意义的查询参数（如 ?id=123），避免把不同文章误判为重复。
    """
    raw = (url or "").strip()
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return re.sub(r"[#?].*$", "", raw).lower()
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return re.sub(r"[#?].*$", "", raw).lower()
    host = parts.hostname.lower().removeprefix("www.")
    try:
        port = parts.port
    except ValueError:
        port = None
    if port and port not in (80, 443):
        host = f"{host}:{port}"
    path = (parts.path or "").rstrip("/")
    query: list[tuple[str, str]] = []
    for key, value in parse_qsl(parts.query, keep_blank_values=True):
        lower = key.lower()
        if lower.startswith("utm") or lower in TRACKING_QUERY_KEYS or lower.startswith("share_"):
            continue
        query.append((key, value))
    qs = urlencode(sorted(query)) if query else ""
    return f"{host}{path}{f'?{qs}' if qs else ''}"


def _title_key(title: str) -> str:
    return re.sub(r"[\W_]+", "", (title or "").lower())


def dedupe_hits(
    sources: list[dict[str, Any]], hits: list[dict[str, Any]], angle: str
) -> list[dict[str, Any]]:
    """按 URL 与标题去重；URL 保留首次出现的原始写法。"""
    seen_urls = {canonical_url_key(s.get("url") or "") for s in sources}
    seen_titles = {
        _title_key(s.get("title") or "")
        for s in sources
        if len(_title_key(s.get("title") or "")) >= 8
    }
    out: list[dict[str, Any]] = []
    for h in hits:
        url = h.get("url") or ""
        key = canonical_url_key(url)
        title_key = _title_key(h.get("title") or "")
        if not key or key in seen_urls:
            continue
        if len(title_key) >= 8 and title_key in seen_titles:
            continue
        seen_urls.add(key)
        if len(title_key) >= 8:
            seen_titles.add(title_key)
        out.append({**h, "angle": angle, "index": len(sources) + len(out)})
    return out


def build_source_block(sources: list[dict[str, Any]]) -> str:
    blocks: list[str] = []
    budget = DIGEST_TOTAL_CHARS
    for i, s in enumerate(sources):
        date = f" | {s.get('date')}" if s.get("date") else ""
        lines = [
            f"[{i}] {s.get('title')}",
            f"    站点：{s.get('site')}{date}",
            f"    链接：{s.get('url')}",
            f"    摘要：{s.get('snippet')}",
        ]
        content = str(s.get("content") or "").strip()
        if content and budget > 0:
            excerpt = content[: min(DIGEST_CONTENT_CHARS, budget)]
            budget -= len(excerpt)
            suffix = "…（全文已保存）" if len(content) > len(excerpt) else ""
            lines.append(f"    正文：{excerpt}{suffix}")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def build_digest_prompt(
    scope: str,
    notes: str,
    source_block: str,
    *,
    confirmed: bool = False,
    brief: dict[str, str] | None = None,
) -> str:
    return (
        f"选题：{scope}{f'\n补充要求：{notes}' if notes and not confirmed else ''}"
        + (f"\n创作方向（观点待检验）：\n{format_brief(brief)}" if brief else "")
        + f"\n\n检索结果：\n{source_block}"
    )


async def _safe_search(query: str) -> dict[str, Any] | None:
    try:
        return await search(query, limit=8, intent="research")
    except Exception:  # noqa: BLE001 — 单个角度失败不影响整体
        return None


async def _fetch_source(page: dict[str, Any]) -> dict[str, Any]:
    if page.get("placeholder"):
        return {"ok": False, "skipped": True, "reason": "占位资料，跳过抓取"}
    url = page.get("url") or ""
    if not url:
        return {"ok": False, "skipped": True, "reason": "缺少链接"}
    try:
        return await fetch_page(url, image_limit=IMAGES_PER_PAGE)
    except Exception as e:  # noqa: BLE001 — 单页抓取失败不影响整体
        return {"ok": False, "reason": str(e) or type(e).__name__}


async def fetch_pages(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """并发抓取每篇资料的整页正文与配图候选。"""
    sem = asyncio.Semaphore(FETCH_CONCURRENCY)

    async def one(page: dict[str, Any]) -> dict[str, Any]:
        async with sem:
            return await _fetch_source(page)

    return await asyncio.gather(*(one(s) for s in sources))


def apply_fetch_result(source: dict[str, Any], res: dict[str, Any]) -> None:
    if res.get("skipped"):
        source["content"] = ""
        source["contentStatus"] = "skipped"
        source["contentError"] = res.get("reason") or ""
        return
    text = str(res.get("text") or "").strip()
    source["content"] = text
    if res.get("ok"):
        if not text:
            source["contentStatus"] = "empty"
            source["contentError"] = "未提取到正文"
            return
        source["contentStatus"] = "ok"
        source["contentLength"] = int(res.get("textLength") or len(text))
        source["contentTruncated"] = bool(res.get("truncated"))
        if res.get("url"):
            source["finalUrl"] = res["url"]
        if not source.get("site") and res.get("siteName"):
            source["site"] = res["siteName"]
    else:
        source["contentStatus"] = "failed"
        source["contentError"] = str(res.get("reason") or "抓取失败")


async def _save_one_image(
    im: dict[str, Any], source_index: int, min_width: int
) -> dict[str, Any] | None:
    remote = im.get("imageUrl") or ""
    if not remote:
        return None
    try:
        p = await fetch_image(remote, min_width=min_width)
    except Exception:  # noqa: BLE001 — 下载失败直接淘汰
        return None
    if not p.get("ok"):
        return None
    local = ""
    data = p.get("data") or b""
    if data:
        try:
            name = f"research-{hash_id(remote)}"
            local = save_asset_bytes(name, data, ext_for_content_type(p.get("contentType", "")))
        except Exception:  # noqa: BLE001 — 落盘失败退回远程地址
            local = ""
    candidate: dict[str, Any] = {
        "id": hash_id(remote),
        "kind": "original",
        "imageUrl": local or remote,
        "remoteUrl": remote,
        "saved": bool(local),
        "sourceIndex": source_index,
        "pageUrl": im.get("pageUrl"),
        "pageTitle": im.get("pageTitle"),
        "pageDate": im.get("pageDate"),
        "caption": im.get("caption") or im.get("pageTitle") or "",
        "siteName": im.get("siteName") or host_of(im.get("pageUrl") or ""),
    }
    for key in ("width", "height", "bytes"):
        if key in p:
            candidate[key] = p[key]
        elif key in im:
            candidate[key] = im[key]
    candidate["credit"] = build_credit(candidate)
    return candidate


async def collect_images(
    sources: list[dict[str, Any]],
    fetched: list[dict[str, Any]] | None = None,
    limit: int = MAX_RESEARCH_IMAGES,
) -> list[dict[str, Any]]:
    """保存资料网页中的配图到本地 assets，供后续配图/封面复用。

    fetched 为与 sources 对齐的 fetch_page 结果；缺省时重新抓取前 5 篇。
    """
    policy = get_config().imagePolicy
    pages = [s for s in sources if s.get("url") and not s.get("placeholder")][:5]
    if fetched is None and not pages:
        return []

    flat: list[dict[str, Any]] = []
    seen: set[str] = set()
    if fetched is not None:
        for src_idx, (source, res) in enumerate(zip(sources, fetched, strict=True)):
            if not res or not res.get("ok"):
                continue
            for im in res.get("images") or []:
                url = im.get("imageUrl")
                if not url or url in seen:
                    continue
                seen.add(url)
                flat.append(
                    {
                        **im,
                        "pageUrl": im.get("pageUrl") or source.get("url"),
                        "pageTitle": im.get("pageTitle") or source.get("title"),
                        "siteName": im.get("siteName") or source.get("site"),
                        "pageDate": source.get("date"),
                        "_sourceIndex": src_idx,
                    }
                )
    else:
        extracted = await asyncio.gather(*(_fetch_for_page(page) for page in pages))
        for src_idx, res in enumerate(extracted):
            for im in res:
                url = im.get("imageUrl")
                if not url or url in seen:
                    continue
                seen.add(url)
                flat.append({**im, "_sourceIndex": src_idx})

    candidates = flat[: limit * 2]
    min_width = policy.minWidth or 600
    sem = asyncio.Semaphore(IMAGE_CONCURRENCY)

    async def one(im: dict[str, Any]) -> dict[str, Any] | None:
        async with sem:
            return await _save_one_image(im, im.get("_sourceIndex") or 0, min_width)

    saved = await asyncio.gather(*(one(im) for im in candidates))
    return [im for im in saved if im][:limit]


async def _fetch_for_page(page: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        res = await fetch_page(page.get("url") or "", image_limit=IMAGES_PER_PAGE)
    except Exception:  # noqa: BLE001 — 单页抓图失败不影响整体
        return []
    if not res.get("ok"):
        return []
    return [
        {
            **im,
            "pageUrl": im.get("pageUrl") or page.get("url"),
            "pageTitle": im.get("pageTitle") or page.get("title"),
            "siteName": im.get("siteName") or page.get("site"),
            "pageDate": page.get("date"),
        }
        for im in res.get("images") or []
    ]


async def run_research(
    topic: str, notes: str = "", on_progress: Any = noop, *, confirmed: dict[str, str] | None = None
) -> dict[str, Any]:
    await report(on_progress, {"stage": "angles", "message": "正在分析创作意图，规划检索方向…"})

    angles: list[str] = []
    brief = confirmed or {}
    scope = brief.get("theme") or topic
    system, prompt = build_angle_prompt(topic, notes, confirmed)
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
            brief = {
                key: plan[key].strip()[:800]
                for key in BRIEF_FIELDS
                if isinstance(plan.get(key), str) and plan[key].strip()
            }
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

    # 先按 URL/标题去重，保留首次出现顺序
    sources: list[dict[str, Any]] = []
    degraded = False
    notes_out: dict[str, None] = {}

    for i, res in enumerate(results):
        if not res:
            continue
        if res.get("degraded"):
            degraded = True
        if res.get("note"):
            notes_out.setdefault(str(res["note"]), None)
        sources.extend(dedupe_hits(sources, res.get("hits") or [], angles[i]))

    if not sources:
        return {
            "brief": brief,
            "topic": topic,
            "angles": angles,
            "sources": [],
            "images": [],
            "digest": None,
            "degraded": True,
            "note": "；".join(notes_out) or "所有检索角度均未返回结果",
        }

    await report(
        on_progress,
        {
            "stage": "fetch",
            "message": f"已去重得到 {len(sources)} 篇资料，正在抓取全文与配图…",
        },
    )
    fetched = await fetch_pages(sources)
    for source, res in zip(sources, fetched, strict=True):
        apply_fetch_result(source, res)
    ok_pages = sum(1 for s in sources if s.get("contentStatus") == "ok")

    await report(
        on_progress,
        {
            "stage": "digest",
            "message": f"已保存 {ok_pages}/{len(sources)} 篇资料全文，正在归纳要点并保存配图素材…",
        },
    )

    source_block = build_source_block(sources)
    image_task = asyncio.create_task(collect_images(sources, fetched))

    digest: dict[str, Any]
    try:
        data, _comp = await complete_json(
            "outline",
            system=DIGEST_SYSTEM,
            prompt=build_digest_prompt(
                scope, notes, source_block, confirmed=bool(confirmed), brief=brief or None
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

    try:
        images = await image_task
    except Exception:  # noqa: BLE001 — 图片收集失败不影响资料产物
        images = []

    return {
        "brief": brief,
        "topic": topic,
        "angles": angles,
        "sources": sources,
        "images": images,
        "digest": digest,
        "degraded": degraded,
        "note": "；".join(notes_out),
    }
