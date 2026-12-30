"""第 1 步：选题 → 搜集资料。

先把选题拆成多个检索角度，并发搜索，再让模型把资料归并成结构化要点。
"""

from __future__ import annotations

import asyncio
import copy
import re
from datetime import date
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit

from app.model_config import get_config
from app.pipeline.common import noop, report
from app.pipeline.illustrate import build_credit, hash_id
from app.pipeline.priority_sources import GUIDE_TEXT
from app.providers.image import ext_for_content_type, save_asset_bytes
from app.providers.llm import complete_json
from app.providers.scrape import fetch_image, fetch_page, host_of
from app.providers.search import search

MAX_RESEARCH_IMAGES = 80
IMAGES_PER_PAGE = 12
FETCH_CONCURRENCY = 6
IMAGE_CONCURRENCY = 4
MAX_IMAGE_QUERIES = 3
IMAGE_SEARCH_LIMIT = 10
DIGEST_CONTENT_CHARS = 1500
DIGEST_TOTAL_CHARS = 24000
DUPLICATE_MIN_CHARS = 80

BRIEF_FIELDS = ("theme", "question", "avoid")

BRIEF_SYSTEM = """你是公众号内容编辑，只规划这次资料搜集要查清什么，不写文章大纲、不预设文章结构、论点或写法，也不设计具体搜索词。
先读用户的补充要求，再看标题。明确要求的分析对象和范围不可缩小、替换或扩大。标题中的人物、产品、热点和比喻只是入口，不能推定为分析对象。
若标题是“某人称/宣布/曝出”这类新闻由头，资料应围绕这件事本身、发生原因、各方反应和对读者的影响去搜集，不要把搜集变成对来源可靠性的求证。若明确要求聚焦某个细分领域，则尊重该限定。
若要求分析行业现状，theme 必须保留该行业全称，question 从行业层面提出，不能改成某个工具的工作流、单一案例、人物考证或技术测评。
比喻要联系选题背后的现实变化，不能擅自解释成字面行为。每项一句简洁中文。
只返回 JSON：{"theme":"这次要查清的主题与范围","question":"资料要回答的核心问题","avoid":"搜集时要避开的方向"}。"""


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
        f"补充要求：{notes}\n原始标题：{topic}。这里只确定资料搜集的主题、核心问题与避开方向，不预设文章结构、论点或写法。",
        None,
    )


async def preview_brief(topic: str, notes: str) -> dict[str, str]:
    prompt, scope = build_brief_prompt(topic, notes)
    plan, _ = await complete_json("outline", system=BRIEF_SYSTEM, prompt=prompt)
    if scope and isinstance(plan, dict):
        plan["theme"] = f"{scope}整体"
    if not isinstance(plan, dict) or not all(
        isinstance(plan.get(key), str) and plan[key].strip() for key in BRIEF_FIELDS
    ):
        raise ValueError("搜集方向不完整，请重试或手动填写")
    return {key: plan[key].strip()[:800] for key in BRIEF_FIELDS}


ANGLE_SYSTEM = """你是公众号内容编辑。先从补充要求理解这次资料搜集要查清什么，区分热点引子和搜集主题，不要按字面解读比喻。
再围绕核心问题设计4-6个互补检索词：优先查清事情本身的最新进展、关键细节、背景原因、当事方或相关人物的说法、对读者的影响和典型案例，可包含不同观点或反证；最多一组用于核实有争议的说法，不要把整组检索变成来源核查。
另给2-3个配图检索词 imageAngles，直接描述想看到的画面主体（人物、产品、现场、图表等），用图片搜索独立搜集配图，不要照搬文字检索词。
只返回 JSON：{"brief":{"theme":"要查清的主题与范围","question":"资料要回答的核心问题","avoid":"搜集时要避开的方向"},"angles":["检索词1","检索词2"],"imageAngles":["配图检索词1","配图检索词2"]}
{guide}
检索词要像真人搜索那样具体，可带时间限定，不要太长。""".replace("{guide}", GUIDE_TEXT)

DIGEST_SYSTEM = """你是公众号内容编辑。根据给定的检索结果，为选题整理一份写作素材包，不是核查报告。
只返回 JSON：
{
  "summary": "300字以内的选题全景概述：事情是什么、为什么发生、对读者意味着什么",
  "angles": ["建议的切入角度1", "角度2", "角度3"],
  "facts": [{"point":"一条可写进文章的细节、事件、案例、数据或背景","kind":"事件/细节/案例/数据/背景/观点/反证之一","sourceIndex":0}],
  "hardFacts": [{"kind":"规格/价格/许可/基准成绩/生态合作/时间线之一","point":"可直接核实的具体数字、型号、价格、许可条款、榜单成绩、合作方或日期","sourceIndex":0}],
  "primaryLinks": [{"label":"官方公告/GitHub/Hugging Face/官方文档","url":"https://...","sourceIndex":0}],
  "quotes": [{"text":"值得引用的原话或表态","speaker":"说话人","sourceIndex":0}],
  "gaps": ["资料中仍缺失的信息（仅编辑内部参考，不写进文章）"]
}
硬性要求：
1. facts 的每一条都必须来自给定资料，sourceIndex 是资料编号，不得编造数据。
2. 资料里没有的具体信息，宁可写进 gaps，也不要凭记忆补充。
3. 优先提取能讲清事情本身和读者关心点的素材：关键进展、具体细节、背景原因、影响、案例和不同观点；facts 至少 5 条（资料充足时），quotes 可以为空数组。
4. hardFacts 专门抽取能撑起信息密度的硬信息：技术规格与参数、价格与成本、开源许可与商用限制、基准测试或榜单成绩、生态合作方、关键时间线。每条尽量带上原始数字或专有名词；资料没有就留空数组，缺失的类别写进 gaps。
5. primaryLinks 只收资料中出现的官方公告、官方网站、GitHub、Hugging Face、官方文档等一手链接，优先保留原始 URL；没有就留空数组。"""


CONFIRMED_ANGLE_SYSTEM = (
    '只返回 JSON {"angles":["具体检索词"],"imageAngles":["配图检索词"]}。'
    "不得改写已确认方向。生成4至6个互补搜索词，"
    "重点覆盖事情本身、背景原因、人物说法、影响与案例，可包含不同观点或反证；"
    "至多一组用于核实争议说法，不要把检索变成来源核查。"
    "另给2-3个配图检索词，直接描述想看到的画面主体（人物、产品、现场、图表等），"
    "用于图片搜索独立搜集配图。"
    + GUIDE_TEXT
)


BRIEF_LABELS = {
    "theme": "搜集主题与范围",
    "question": "想弄清的核心问题",
    "avoid": "搜集避开的方向",
}


def format_brief(brief: dict[str, str] | None) -> str:
    """把搜集方向排成可读的条目，只输出精简后的字段，避免旧字段混入提示词。"""
    if not brief:
        return ""
    return "\n".join(
        f"- {BRIEF_LABELS[key]}：{brief[key]}" for key in BRIEF_FIELDS if brief.get(key)
    )


def build_angle_prompt(
    topic: str, notes: str = "", confirmed: dict[str, str] | None = None
) -> tuple[str, str]:
    """返回（system 提示词，用户提示词）。"""
    if confirmed:
        return (
            CONFIRMED_ANGLE_SYSTEM,
            f"当前日期：{date.today()}。已确认的搜集方向：\n{format_brief(confirmed)}",
        )
    return ANGLE_SYSTEM, f"选题：{topic}{f'\n补充要求：{notes}' if notes else ''}"


TRACKING_QUERY_KEYS = {
    "spm",
    "from",
    "source",
    "ref",
    "referrer",
    "usercode",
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
        + (f"\n搜集方向：\n{format_brief(brief)}" if brief else "")
        + f"\n\n检索结果：\n{source_block}"
    )


async def _safe_search(query: str) -> dict[str, Any] | None:
    try:
        return await search(query, limit=8, intent="research")
    except Exception:  # noqa: BLE001 — 单个角度失败不影响整体
        return None


async def _safe_image_search(query: str) -> dict[str, Any] | None:
    try:
        return await search(query, limit=IMAGE_SEARCH_LIMIT, intent="image")
    except Exception:  # noqa: BLE001 — 单个配图检索词失败不影响整体
        return None


def pick_image_queries(raw: Any, scope: str) -> list[str]:
    """配图检索词：优先用模型规划的画面检索词，缺失时按主题兜底。"""
    queries: list[str] = []
    if isinstance(raw, list):
        for item in raw:
            value = item.strip()[:80] if isinstance(item, str) else ""
            if value and value not in queries:
                queries.append(value)
    if not queries:
        base = (scope or "").strip()
        if base:
            queries = [base, f"{base} 现场 图片"]
    return queries[:MAX_IMAGE_QUERIES]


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


def _content_key(text: str) -> str:
    return re.sub(r"\s+", "", text or "")


def _same_content(a: str, b: str) -> bool:
    return a == b


def dedupe_source_content(sources: list[dict[str, Any]]) -> None:
    """不同 URL 抓到同一篇正文时只保留第一篇，其余清空正文并标记 duplicate。

    常见于带来源参数（?userCode=、?from= 等）的镜像地址；清空后正文提示词不会重复使用同一篇资料。
    """
    seen: list[tuple[int, str]] = []
    for idx, source in enumerate(sources):
        if source.get("contentStatus") != "ok":
            continue
        key = _content_key(str(source.get("content") or ""))
        if len(key) < DUPLICATE_MIN_CHARS:
            continue
        first = next((i for i, other in seen if _same_content(key, other)), None)
        if first is None:
            seen.append((idx, key))
            continue
        source["content"] = ""
        source["contentStatus"] = "duplicate"
        source["contentError"] = f"与第 {first + 1} 篇资料正文相同"
        source.pop("contentLength", None)
        source.pop("contentTruncated", None)


async def _save_one_image(
    im: dict[str, Any], source_index: int | None, min_width: int
) -> dict[str, Any] | None:
    remote = im.get("imageUrl") or ""
    if not remote:
        return None
    try:
        p = await fetch_image(
            remote, min_width=min_width, referer=str(im.get("pageUrl") or "")
        )
    except Exception:  # noqa: BLE001 — 下载失败直接淘汰
        return None
    if not p.get("ok"):
        return None
    local = ""
    data = p.get("data") or b""
    if data:
        try:
            name = f"research-{hash_id(remote)}"
            local = save_asset_bytes(data, name, ext_for_content_type(p.get("contentType", "")))
        except Exception:  # noqa: BLE001 — 落盘失败退回远程地址
            local = ""
    candidate: dict[str, Any] = {
        "id": hash_id(remote),
        "kind": "original",
        "imageUrl": local or remote,
        "remoteUrl": remote,
        "saved": bool(local),
        "pageUrl": im.get("pageUrl"),
        "pageTitle": im.get("pageTitle"),
        "pageDate": im.get("pageDate"),
        "caption": im.get("caption") or im.get("pageTitle") or "",
        "siteName": im.get("siteName") or host_of(im.get("pageUrl") or ""),
    }
    if source_index is not None:
        candidate["sourceIndex"] = source_index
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
    *,
    index_offset: int = 0,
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
                        "_sourceIndex": src_idx + index_offset,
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
                flat.append({**im, "_sourceIndex": src_idx + index_offset})

    candidates = _spread_candidates(flat, limit * 3)
    min_width = policy.minWidth or 600
    sem = asyncio.Semaphore(IMAGE_CONCURRENCY)

    async def one(im: dict[str, Any]) -> dict[str, Any] | None:
        async with sem:
            return await _save_one_image(im, im.get("_sourceIndex") or 0, min_width)

    saved: list[dict[str, Any]] = []
    batch_size = 16
    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        got = await asyncio.gather(*(one(im) for im in batch))
        saved.extend(im for im in got if im)
        if len(saved) >= limit:
            break
    return saved[:limit]


async def collect_search_images(
    results: list[dict[str, Any] | None],
    queries: list[str] | None = None,
    limit: int = MAX_RESEARCH_IMAGES,
) -> list[dict[str, Any]]:
    """独立搜集配图：用图片搜索（intent="image"）的结果直接取原图地址。

    搜索结果带 imageUrl 时直接下载校验；百炼/方舟等只返回网页地址时，
    回退到抓取这些结果页的配图。与文字资料的来源编号无关，不写 sourceIndex。
    """
    policy = get_config().imagePolicy
    flat: list[dict[str, Any]] = []
    seen: set[str] = set()
    pages: list[tuple[int, dict[str, Any]]] = []
    seen_pages: set[str] = set()
    for qi, res in enumerate(results):
        if not isinstance(res, dict):
            continue
        query = queries[qi] if queries and qi < len(queries) else ""
        for hit in res.get("hits") or []:
            if not isinstance(hit, dict) or hit.get("placeholder"):
                continue
            image_url = hit.get("imageUrl")
            if isinstance(image_url, str) and re.match(r"^https?://", image_url):
                if image_url in seen:
                    continue
                seen.add(image_url)
                flat.append(
                    {
                        "imageUrl": image_url,
                        "pageUrl": hit.get("url"),
                        "pageTitle": hit.get("title"),
                        "pageDate": hit.get("date"),
                        "siteName": hit.get("site") or host_of(hit.get("url") or image_url),
                        "caption": hit.get("title") or "",
                        "query": query,
                        "_sourceIndex": -(qi + 1),
                    }
                )
            elif hit.get("url") and hit["url"] not in seen_pages:
                seen_pages.add(hit["url"])
                pages.append((qi, hit))

    extracted = await asyncio.gather(*(_fetch_for_page(page) for _, page in pages[:5]))
    for pi, ((qi, page), imgs) in enumerate(zip(pages[:5], extracted, strict=True)):
        query = queries[qi] if queries and qi < len(queries) else ""
        for im in imgs:
            url = im.get("imageUrl")
            if not url or url in seen:
                continue
            seen.add(url)
            flat.append(
                {
                    **im,
                    "pageUrl": im.get("pageUrl") or page.get("url"),
                    "pageTitle": im.get("pageTitle") or page.get("title"),
                    "siteName": im.get("siteName") or page.get("site"),
                    "pageDate": im.get("pageDate") or page.get("date"),
                    "query": query,
                    "_sourceIndex": -(100 + pi),
                }
            )

    candidates = _spread_candidates(flat, limit * 3)
    min_width = policy.minWidth or 600
    sem = asyncio.Semaphore(IMAGE_CONCURRENCY)

    async def one(im: dict[str, Any]) -> dict[str, Any] | None:
        async with sem:
            return await _save_one_image(im, None, min_width)

    saved: list[dict[str, Any]] = []
    batch_size = 16
    for start in range(0, len(candidates), batch_size):
        batch = candidates[start : start + batch_size]
        got = await asyncio.gather(*(one(im) for im in batch))
        saved.extend(im for im in got if im)
        if len(saved) >= limit:
            break
    return saved[:limit]


def merge_images(
    *groups: list[dict[str, Any]],
    limit: int = MAX_RESEARCH_IMAGES,
) -> list[dict[str, Any]]:
    """多路图片轮流合并去重：资料页配图与独立图片搜索的结果交替保留。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    offsets = [0] * len(groups)
    while len(out) < limit:
        progressed = False
        for gi, group in enumerate(groups):
            while offsets[gi] < len(group):
                im = group[offsets[gi]]
                offsets[gi] += 1
                key = im.get("remoteUrl") or im.get("imageUrl")
                if not isinstance(key, str) or not key or key in seen:
                    continue
                seen.add(key)
                out.append(im)
                progressed = True
                break
            if len(out) >= limit:
                return out
        if not progressed:
            break
    return out


def _spread_candidates(flat: list[dict[str, Any]], max_count: int) -> list[dict[str, Any]]:
    """按资料轮流取图：先每篇资料各取第 1 张，再取第 2 张……避免图片全堆在前几篇资料。"""
    groups: dict[int, list[dict[str, Any]]] = {}
    order: list[int] = []
    for im in flat:
        idx = int(im.get("_sourceIndex") or 0)
        if idx not in groups:
            groups[idx] = []
            order.append(idx)
        groups[idx].append(im)
    out: list[dict[str, Any]] = []
    depth = 0
    while len(out) < max_count:
        progressed = False
        for idx in order:
            group = groups[idx]
            if depth < len(group):
                out.append(group[depth])
                progressed = True
                if len(out) >= max_count:
                    return out
        if not progressed:
            break
        depth += 1
    return out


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


def _clean_hard_facts(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        point = str(item.get("point") or "").strip()
        if not point:
            continue
        fact: dict[str, Any] = {
            "kind": str(item.get("kind") or "硬信息").strip() or "硬信息",
            "point": point[:300],
        }
        sidx = item.get("sourceIndex")
        if type(sidx) is int:
            fact["sourceIndex"] = sidx
        out.append(fact)
        if len(out) >= 20:
            break
    return out


def _clean_primary_links(raw: Any) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict):
            continue
        url = str(item.get("url") or "").strip()
        if not url.startswith(("http://", "https://")) or url in seen:
            continue
        label = str(item.get("label") or "").strip() or url
        link: dict[str, Any] = {"label": label[:80], "url": url}
        sidx = item.get("sourceIndex")
        if type(sidx) is int:
            link["sourceIndex"] = sidx
        seen.add(url)
        out.append(link)
        if len(out) >= 10:
            break
    return out


async def build_digest(
    scope: str,
    notes: str,
    source_block: str,
    *,
    confirmed: bool = False,
    brief: dict[str, str] | None = None,
) -> dict[str, Any]:
    """把给定资料归纳成素材包；归纳失败时也返回一个可用的 digest。"""
    try:
        data, _comp = await complete_json(
            "outline",
            system=DIGEST_SYSTEM,
            prompt=build_digest_prompt(scope, notes, source_block, confirmed=confirmed, brief=brief),
        )
        data = data if isinstance(data, dict) else {}
        digest: dict[str, Any] = {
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
        hard_facts = _clean_hard_facts(data.get("hardFacts"))
        primary_links = _clean_primary_links(data.get("primaryLinks"))
        if hard_facts:
            digest["hardFacts"] = hard_facts
        if primary_links:
            digest["primaryLinks"] = primary_links
        return digest
    except Exception as e:  # noqa: BLE001 — 归纳失败也给一个可用的 digest
        return {
            "summary": "",
            "angles": [],
            "facts": [],
            "quotes": [],
            "gaps": [f"资料归纳失败：{e}"],
        }


GAP_QUERY_SYSTEM = (
    '只返回 JSON {"queries":["检索词"]}。你是公众号内容编辑，根据给定的资料缺口'
    "为每个缺口设计 1 至 2 个具体、简短的搜索词，优先查清缺失的事实、数据、背景、"
    "当事方说法或案例；不要把缺口原句照搬成搜索词。最多返回 8 个检索词。"
)

MAX_GAP_QUERIES = 8
MAX_MANUAL_CONTENT_CHARS = 50000


async def plan_gap_queries(
    gaps: list[str],
    *,
    topic: str = "",
    brief: dict[str, str] | None = None,
) -> list[str]:
    """把资料缺口转成具体检索词；模型失败时退回缺口原句。"""
    cleaned = [str(g).strip() for g in gaps if str(g).strip()]
    if not cleaned:
        return []
    prompt = (
        f"选题：{brief.get('theme') if brief else topic}\n搜集方向：\n{format_brief(brief)}\n\n"
        if brief
        else f"选题：{topic}\n\n"
    )
    prompt += "资料缺口：\n" + "\n".join(f"- {g}" for g in cleaned)
    queries: list[str] = []
    try:
        data, _comp = await complete_json("outline", system=GAP_QUERY_SYSTEM, prompt=prompt)
        raw = data.get("queries") if isinstance(data, dict) else None
        if isinstance(raw, list):
            queries = [q.strip() for q in raw if isinstance(q, str) and q.strip()]
    except Exception:  # noqa: BLE001 — 规划失败时退回缺口原句
        queries = []
    if not queries:
        queries = cleaned
    out: list[str] = []
    for q in queries:
        if q not in out:
            out.append(q[:120])
    return out[:MAX_GAP_QUERIES]


def _note_text(*parts: Any) -> str:
    seen: list[str] = []
    for part in parts:
        for item in str(part or "").split("；"):
            item = item.strip()
            if item and item not in seen:
                seen.append(item)
    return "；".join(seen)


async def supplement_gaps(
    topic: str,
    notes: str,
    research: dict[str, Any] | None,
    gaps: list[str] | None = None,
    on_progress: Any = noop,
) -> dict[str, Any]:
    """针对资料缺口补搜：只用新检索词查缺补漏，合并后重新归纳素材包。"""
    if not isinstance(research, dict):
        raise ValueError("请先搜集资料，再进行缺口补搜")
    old = copy.deepcopy(research)
    existing = [s for s in old.get("sources") or [] if isinstance(s, dict)]
    brief = old.get("brief") or {}
    digest = old.get("digest") or {}
    raw_gaps = gaps if gaps is not None else (digest.get("gaps") or [])
    clean_gaps = [str(g).strip() for g in raw_gaps if str(g).strip()]
    if not clean_gaps:
        raise ValueError("没有需要补搜的资料缺口")

    scope = brief.get("theme") or topic
    await report(on_progress, {"stage": "gaps", "message": "正在把资料缺口转成检索词…"})
    queries = await plan_gap_queries(clean_gaps[:10], topic=topic, brief=brief or None)
    if not queries:
        raise ValueError("没有可用的补搜检索词")

    await report(
        on_progress,
        {"stage": "search", "message": f"正在按 {len(queries)} 个补搜词查找资料…", "angles": queries},
    )
    results = await asyncio.gather(*(_safe_search(q) for q in queries))
    new_sources: list[dict[str, Any]] = []
    degraded = bool(old.get("degraded"))
    notes_out: list[str] = [old.get("note") or ""]
    for i, res in enumerate(results):
        if not res:
            continue
        if res.get("degraded"):
            degraded = True
        if res.get("note"):
            notes_out.append(str(res["note"]))
        new_sources.extend(dedupe_hits(existing + new_sources, res.get("hits") or [], queries[i]))

    if not new_sources:
        await report(on_progress, {"stage": "digest", "message": "没有找到新的资料，保留现有资料包"})
        old["degraded"] = degraded
        old["note"] = _note_text(*notes_out)
        return old

    await report(
        on_progress,
        {"stage": "fetch", "message": f"补搜到 {len(new_sources)} 篇新资料，正在抓取全文与配图…"},
    )
    fetched = await fetch_pages(new_sources)
    for source, res in zip(new_sources, fetched, strict=True):
        apply_fetch_result(source, res)

    await report(
        on_progress,
        {"stage": "digest", "message": "正在合并资料并重新归纳要点…"},
    )
    merged = existing + new_sources
    image_task = asyncio.create_task(
        collect_images(new_sources, fetched, index_offset=len(existing))
    )
    new_digest = await build_digest(
        scope,
        notes,
        build_source_block(merged),
        confirmed=bool(brief),
        brief=brief or None,
    )
    try:
        new_images = await image_task
    except Exception:  # noqa: BLE001 — 图片收集失败不影响资料产物
        new_images = []

    angles = [str(a) for a in (old.get("angles") or [])]
    for q in queries:
        if q not in angles:
            angles.append(q)
    old["angles"] = angles
    old["sources"] = merged
    old["images"] = [im for im in (old.get("images") or []) if isinstance(im, dict)] + new_images
    old["digest"] = new_digest
    old["degraded"] = degraded
    old["note"] = _note_text(*notes_out)
    return old


def _manual_payload(manual: Any) -> dict[str, str]:
    if not isinstance(manual, dict):
        raise ValueError("手动补充的资料格式不正确")
    out: dict[str, str] = {}
    limits = {
        "url": 2000,
        "title": 200,
        "site": 100,
        "date": 40,
        "snippet": 500,
        "content": MAX_MANUAL_CONTENT_CHARS,
    }
    for key, limit in limits.items():
        value = manual.get(key)
        out[key] = value.strip()[:limit] if isinstance(value, str) else ""
    return out


async def add_manual_source(
    topic: str,
    notes: str,
    research: dict[str, Any] | None,
    manual: Any,
    on_progress: Any = noop,
) -> dict[str, Any]:
    """手动补充一条资料：可贴链接抓全文，也可直接粘贴正文，合并后重新归纳。"""
    data = _manual_payload(manual)
    url, title, content = data["url"], data["title"], data["content"]
    if not url and not content:
        raise ValueError("请填写资料链接或粘贴正文内容")
    if url and not re.match(r"^https?://", url, re.IGNORECASE):
        raise ValueError("资料链接需以 http:// 或 https:// 开头")

    old = copy.deepcopy(research) if isinstance(research, dict) else {}
    existing = [s for s in old.get("sources") or [] if isinstance(s, dict)]
    if url:
        key = canonical_url_key(url)
        if any(canonical_url_key(s.get("url") or "") == key for s in existing):
            raise ValueError("这条链接已在资料来源中")
    if title:
        title_key = _title_key(title)
        if len(title_key) >= 8 and any(
            _title_key(s.get("title") or "") == title_key for s in existing
        ):
            raise ValueError("同名资料已在资料来源中")

    await report(on_progress, {"stage": "fetch", "message": "正在处理手动补充的资料…"})
    source: dict[str, Any] = {
        "title": title,
        "url": url,
        "snippet": data["snippet"],
        "site": data["site"] or (host_of(url) if url else ""),
        "date": data["date"],
        "angle": "手动补充",
        "manual": True,
        "index": len(existing),
    }

    fetched_for_images: list[dict[str, Any]] | None = None
    if content:
        text = content
        if len(text) > MAX_MANUAL_CONTENT_CHARS:
            text = text[:MAX_MANUAL_CONTENT_CHARS]
        source["content"] = text
        source["contentStatus"] = "ok"
        source["contentLength"] = len(text)
        source["contentTruncated"] = len(content) > MAX_MANUAL_CONTENT_CHARS
        if not source["title"]:
            source["title"] = (url or "手动补充资料")[:200]
    else:
        res = await _fetch_source(source)
        if res.get("skipped") or not res.get("ok"):
            reason = res.get("reason") or "抓取失败"
            raise ValueError(f"页面抓取失败：{reason}。可以改为直接粘贴正文内容")
        apply_fetch_result(source, res)
        if source.get("contentStatus") != "ok":
            raise ValueError("页面未提取到正文，请改为直接粘贴正文内容")
        if not source["title"]:
            source["title"] = str(res.get("title") or url)[:200]
        if not source.get("site") and res.get("siteName"):
            source["site"] = res["siteName"]
        fetched_for_images = [res]

    brief = old.get("brief") or {}
    scope = brief.get("theme") or topic
    await report(on_progress, {"stage": "digest", "message": "已补充资料，正在重新归纳要点…"})
    merged = existing + [source]
    image_task = (
        asyncio.create_task(
            collect_images([source], fetched_for_images, index_offset=source["index"])
        )
        if fetched_for_images is not None
        else None
    )
    digest = await build_digest(
        scope,
        notes,
        build_source_block(merged),
        confirmed=bool(brief),
        brief=brief or None,
    )
    new_images: list[dict[str, Any]] = []
    if image_task is not None:
        try:
            new_images = await image_task
        except Exception:  # noqa: BLE001 — 图片收集失败不影响资料产物
            new_images = []

    angles = [str(a) for a in (old.get("angles") or [])]
    old["topic"] = old.get("topic") or topic
    old["brief"] = brief
    old["angles"] = angles
    old["sources"] = merged
    old["images"] = [im for im in (old.get("images") or []) if isinstance(im, dict)] + new_images
    old["digest"] = digest
    old["degraded"] = bool(old.get("degraded"))
    old["note"] = str(old.get("note") or "")
    return old


async def run_research(
    topic: str, notes: str = "", on_progress: Any = noop, *, confirmed: dict[str, str] | None = None
) -> dict[str, Any]:
    await report(on_progress, {"stage": "angles", "message": "正在分析创作意图，规划检索方向…"})

    angles: list[str] = []
    raw_image_angles: Any = None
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
        if isinstance(data, dict):
            raw_image_angles = data.get("imageAngles")
        plan = data.get("brief") if isinstance(data, dict) else None
        if not confirmed and isinstance(plan, dict):
            brief = {
                key: plan[key].strip()[:800]
                for key in BRIEF_FIELDS
                if isinstance(plan.get(key), str) and plan[key].strip()
            }
            scope = brief.get("theme") or scope
    except Exception:  # noqa: BLE001 — 与旧版一致，失败走默认角度
        angles = []
    if not angles:
        angles = [scope, f"{scope} 最新进展", f"{scope} 影响 分析"]
    image_queries = pick_image_queries(raw_image_angles, scope)

    await report(
        on_progress,
        {
            "stage": "search",
            "message": f"正在检索 {len(angles)} 个角度，并独立搜集配图…",
            "angles": angles,
        },
    )

    results, image_results = await asyncio.gather(
        asyncio.gather(*(_safe_search(q) for q in angles)),
        asyncio.gather(*(_safe_image_search(q) for q in image_queries)),
    )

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
        try:
            fallback_images = await collect_search_images(image_results, image_queries)
        except Exception:  # noqa: BLE001
            fallback_images = []
        return {
            "brief": brief,
            "topic": topic,
            "angles": angles,
            "imageQueries": image_queries,
            "sources": [],
            "images": fallback_images,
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
    dedupe_source_content(sources)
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
    search_image_task = asyncio.create_task(collect_search_images(image_results, image_queries))

    digest = await build_digest(
        scope,
        notes,
        source_block,
        confirmed=bool(confirmed),
        brief=brief or None,
    )

    try:
        page_images = await image_task
    except Exception:  # noqa: BLE001 — 图片收集失败不影响资料产物
        page_images = []
    try:
        search_images = await search_image_task
    except Exception:  # noqa: BLE001 — 独立图片搜集失败不影响资料产物
        search_images = []
    images = merge_images(page_images, search_images)

    result: dict[str, Any] = {
        "brief": brief,
        "topic": topic,
        "angles": angles,
        "imageQueries": image_queries,
        "sources": sources,
        "images": images,
        "digest": digest,
        "degraded": degraded,
        "note": "；".join(notes_out),
        "autoSupplemented": False,
    }

    gaps = _usable_gaps(digest)
    if gaps and not degraded:
        await report(
            on_progress,
            {
                "stage": "gaps",
                "message": f"首次搜集完成，发现 {len(gaps)} 个资料缺口，正在自动换词补搜一轮…",
            },
        )
        try:
            supplemented = await supplement_gaps(topic, notes, result, None, on_progress=on_progress)
            supplemented["autoSupplemented"] = True
            result = supplemented
        except Exception:  # noqa: BLE001 — 自动补搜失败不阻断首轮结果
            result["autoSupplemented"] = False
    return result


def _usable_gaps(digest: Any) -> list[str]:
    """自动补搜的触发条件：归纳成功且确实列出了缺口。"""
    if not isinstance(digest, dict):
        return []
    summary = str(digest.get("summary") or "").strip()
    facts = [f for f in (digest.get("facts") or []) if isinstance(f, dict)]
    if not summary and not facts:
        return []
    if summary.startswith("资料归纳失败"):
        return []
    gaps = [str(g).strip() for g in (digest.get("gaps") or []) if str(g).strip()]
    return gaps
