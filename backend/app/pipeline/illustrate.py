"""第 4 步：按章节找配图。

优先复用资料搜集阶段保存的图片素材，再搜新闻报道页/官网页 → 抓页面里的大图 → 校验可用性
→ 可选视觉审核判断是否合适；没有合适原图时按章节生成示意图。
候选不做数值打分，排序以原始顺序和视觉审核结果为准。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from app.model_config import get_config
from app.pipeline.common import noop, report
from app.providers.image import download_asset, generate_image
from app.providers.llm import complete, complete_json
from app.providers.scrape import extract_images, host_of, probe_image
from app.providers.search import search

VISION_SYSTEM = """你在为文章章节挑选配图。看图后判断它是否真的贴合章节主题，不需要打分。
只返回 JSON：{"suitable": true, "reason": "一句具体理由", "caption": "客观中文图注"}。
suitable 只能是 true 或 false。以画面为准，不把网页标题当成图片内容。
广告、装饰图、仅行业相关的泛图、人物/产品/事件或时间明显不符的图片判为 false。"""

SEARCH_TERMS_SYSTEM = (
    '根据正文提取主体、事件、时间及场景。仅输出 JSON {"zh":"中文检索词","en":"英文检索词"}。'
    "企业动态找现场，产品找实拍，技术找架构图，数据找原始图表，竞争找对比图，展望找概念图。不要虚构事件。"
)


def build_search_terms_prompt(article: dict[str, Any], section: dict[str, Any]) -> str:
    fallback = build_query(article, section)
    return f"文章：{article.get('title')}\n正文：{section.get('markdown', '')[:2400]}\n画面建议：{fallback}"


def build_vision_prompt(
    article: dict[str, Any], section: dict[str, Any], candidate: dict[str, Any]
) -> str:
    return (
        f"文章：{article.get('title')}\n"
        f"章节：{section.get('heading')}\n"
        f"期望画面：{section.get('imageHint') or '（未指定）'}\n"
        f"正文：{(section.get('markdown') or '')[:2400]}\n"
        f"来源：{candidate.get('pageUrl')} {candidate.get('pageTitle')} {candidate.get('pageDate')}\n"
        "请判断这张图是否合适。"
        '只返回 JSON：{"suitable": true, "reason": "一句具体理由", "caption": "客观中文图注"}。'
    )


def build_generated_prompt(section: dict[str, Any], article: dict[str, Any]) -> str:
    return (
        "为一篇中文文章绘制章节配图，写实新闻摄影风格，画面干净专业，不要出现任何文字和水印。\n"
        f"文章主题：{article.get('title')}\n"
        f"本节主题：{section.get('heading')}\n"
        f"正文依据：{(section.get('markdown') or '')[:1400]}\n"
        f"画面内容：{section.get('imageHint') or section.get('heading')}"
    )


async def search_terms(article: dict, section: dict) -> list[str]:
    fallback = build_query(article, section)
    if not section.get("markdown"):
        return [fallback]
    try:
        plan, _ = await complete_json(
            "outline",
            system=SEARCH_TERMS_SYSTEM,
            prompt=build_search_terms_prompt(article, section),
        )
        terms = [plan.get("zh"), plan.get("en")]
        queries = [term.strip()[:160] for term in terms if isinstance(term, str) and term.strip()]
        return list(dict.fromkeys([*queries, fallback, f"{section.get('heading')} 官方图片"]))[:2]
    except Exception:
        return [fallback, f"{article.get('title')} {section.get('heading')} 官方图片"]


def cited_indexes(section: dict) -> list[int]:
    indexes = [int(value) for value in re.findall(r"\[(\d{1,3})\]", section.get("markdown") or "")]
    indexes.extend(value for value in section.get("sourceIndexes") or [] if isinstance(value, int))
    return list(dict.fromkeys(indexes))


def cited_pages(section: dict, sources: list) -> list:
    return [
        sources[index]
        for index in cited_indexes(section)
        if 0 <= index < len(sources)
        and not sources[index].get("placeholder")
        and sources[index].get("url")
    ][:3]


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _policy() -> Any:
    return get_config().imagePolicy


def image_keys(item: dict[str, Any]) -> set[str]:
    """候选图的去重键：同时看展示地址和远程原图地址。"""
    keys: set[str] = set()
    for key in ("imageUrl", "remoteUrl"):
        value = item.get(key)
        if isinstance(value, str) and value:
            keys.add(value)
    return keys


def has_suitable(candidates: list[dict[str, Any]]) -> bool:
    return any(item.get("visionOk") is True for item in candidates)


def _vision_order(item: dict[str, Any]) -> int:
    value = item.get("visionOk")
    if value is True:
        return 2
    if value is False:
        return 0
    return 1


def sort_candidates(candidates: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """视觉审核通过的排前，不合适的排后，未审核的保持原顺序居中。"""
    return sorted(candidates, key=_vision_order, reverse=True)


def _to_base36(n: int) -> str:
    if n == 0:
        return "0"
    out = ""
    while n:
        n, r = divmod(n, 36)
        out = _B36[r] + out
    return out


def hash_id(s: str) -> str:
    """DJB2，按 JS 的 UTF-16 码元遍历，输出 img + base36。"""
    h = 5381
    raw = s.encode("utf-16-le")
    for i in range(0, len(raw), 2):
        unit = raw[i] | (raw[i + 1] << 8)
        h = ((h << 5) + h + unit) & 0xFFFFFFFF
    return f"img{_to_base36(h)}"


# ---------- 主流程 ----------


async def run_illustrate(
    article: dict[str, Any],
    outline: dict[str, Any] | None = None,
    on_progress: Any = noop,
    verify: bool = True,
    *,
    sources: list | None = None,
    images: list | None = None,
    previous: dict | None = None,
    options: dict | None = None,
) -> dict[str, Any]:
    options = options or {}
    policy = _policy()
    fallback = options.get("fallback", True) is True and policy.fallbackToGenerated is not False
    target = options.get("sectionId")
    generate = options.get("generate") is True
    custom = str(options.get("query") or "").strip()[:160]
    saved = {item["sectionId"]: item for item in (previous or {}).get("sections", [])}
    sections = article.get("sections") or []
    if (target and target not in {item["id"] for item in sections}) or (generate and not target):
        raise ValueError("请选择有效章节")
    reserved: set[str] = set()
    for key, old in saved.items():
        for item in old.get("candidates", []):
            if item.get("id") == old.get("chosenId") and (
                old.get("locked") or (target and target != key) or item.get("kind") == "uploaded"
            ):
                reserved.update(image_keys(item))
    results: list[dict[str, Any]] = []
    degraded = False
    notes: dict[str, None] = {}

    for i, sec in enumerate(sections):
        old = saved.get(sec["id"], {})
        if old.get("locked") or (target and target != sec["id"]):
            if old:
                results.append(old)
            continue
        uploads = [item for item in old.get("candidates", []) if item.get("kind") == "uploaded"]
        if generate:
            image = await make_illustration(
                {**sec, "imageHint": custom or sec.get("imageHint")}, article, i
            )
            results.append(
                {
                    **old,
                    "sectionId": sec["id"],
                    "heading": sec["heading"],
                    "query": custom or old.get("query", ""),
                    "chosenId": image["id"],
                    "candidates": [image, *old.get("candidates", [])],
                    "error": "",
                }
            )
            continue
        await report(
            on_progress,
            {
                "stage": "section",
                "index": i,
                "total": len(sections),
                "message": f"正在为第 {i + 1}/{len(sections)} 节找配图：{sec.get('heading')}",
            },
        )

        candidates: list[dict[str, Any]] = []
        seen = set(reserved)
        queries: list[str] = []

        # 1) 先使用资料搜集阶段保存的图片；合适时不再提取检索词或搜图
        if not custom and images:
            fresh = [
                item for item in research_candidates(images, sec) if not (image_keys(item) & seen)
            ]
            for item in fresh:
                seen.update(image_keys(item))
            if verify and fresh:
                await report(
                    on_progress,
                    {
                        "stage": "verify",
                        "index": i,
                        "message": f"正在审核资料中保存的第 {i + 1} 节候选图（{len(fresh)} 张）…",
                    },
                )
                fresh = await vision_rank(fresh, sec, article)
            candidates.extend(fresh)
            candidates = sort_candidates(candidates)

        # 2) 资料图不够或都不合适时，再按检索词搜新闻页/官网
        need_search = True
        if not custom and candidates:
            need_search = verify and not has_suitable(candidates)
        if need_search:
            terms = [custom] if custom else await search_terms(article, sec)
            pages = [] if custom else cited_pages(sec, sources or [])
            visited = set()
            for term in terms:
                if not custom and candidates and (not verify or has_suitable(candidates)):
                    break
                queries.append(term)
                try:
                    res = await search(term, limit=6, intent="image")
                except Exception:
                    res = {"degraded": True, "note": "部分检索失败"}
                degraded |= bool(res.get("degraded"))
                if res.get("note"):
                    notes.setdefault(str(res["note"]), None)
                pages.extend(hit for hit in res.get("hits", []) if not hit.get("placeholder"))
                unique = {
                    page["url"]: page
                    for page in pages
                    if page.get("url") and page["url"] not in visited
                }
                batch = list(unique.values())[:5]
                visited.update(page["url"] for page in batch)
                pages = []
                fresh = (
                    [
                        item
                        for item in await collect_from_pages(batch, sec)
                        if not (image_keys(item) & seen)
                    ]
                    if batch
                    else []
                )
                for item in fresh:
                    seen.update(image_keys(item))
                if verify and fresh:
                    await report(
                        on_progress,
                        {
                            "stage": "verify",
                            "index": i,
                            "message": f"正在审核第 {i + 1} 节的 {len(fresh)} 张图片…",
                        },
                    )
                    fresh = await vision_rank(fresh, sec, article)
                candidates.extend(fresh)
                candidates = sort_candidates(candidates)
                if candidates and (not verify or has_suitable(candidates)):
                    break
        candidates = candidates[: policy.candidatesPerSection or 6]
        chosen = next((item for item in candidates if item.get("visionOk") is True), None)
        if chosen:
            reserved.update(image_keys(chosen))
        generated: dict[str, Any] | None = None

        uploaded = next((item for item in uploads if item["id"] == old.get("chosenId")), None)
        if fallback and not chosen and not uploaded and (verify or not candidates):
            await report(
                on_progress,
                {"stage": "generate", "index": i, "message": "未找到合适原图，正在生成示意图…"},
            )
            try:
                context = {**sec, "imageHint": custom} if custom else sec
                generated = await make_illustration(context, article, i)
            except Exception as e:  # noqa: BLE001
                generated = {"error": str(e) or type(e).__name__}
            if generated and not generated.get("error"):
                chosen = generated
                candidates.insert(0, generated)

        if target and not candidates and old.get("candidates"):
            reason = (generated or {}).get("error") or "未找到新图"
            results.append({**old, "error": f"{reason}，已保留原候选"})
            continue
        candidates = uploads + candidates
        if not target:
            chosen = uploaded or chosen
        elif not chosen and old.get("chosenId"):
            chosen = next(
                (item for item in old["candidates"] if item["id"] == old["chosenId"]), None
            )
            if chosen and not any(item["id"] == chosen["id"] for item in candidates):
                candidates.append(chosen)
        results.append(
            {
                "sectionId": sec.get("id"),
                "heading": sec.get("heading"),
                "query": " / ".join(queries),
                "chosenId": chosen.get("id") if chosen else None,
                "candidates": candidates,
                "error": ""
                if chosen
                else (
                    (generated or {}).get("error")
                    or ("请手动确认候选图" if candidates else "未找到可用配图")
                ),
            }
        )

    return {
        "sections": results,
        "degraded": degraded,
        "note": "；".join(notes),
    }


# ---------- 候选收集 ----------


def build_query(article: dict[str, Any], section: dict[str, Any]) -> str:
    hint = (section.get("imageHint") or "").strip()
    if hint:
        return hint
    return f"{article.get('title')} {section.get('heading')} 现场 照片"


def is_usable_image(url: Any) -> bool:
    """资料阶段保存的本地素材（/assets/…）或远程 http(s) 图片都可作为候选。"""
    return isinstance(url, str) and (url.startswith("/assets/") or bool(re.match(r"^https?:", url)))


def research_image_candidate(im: dict[str, Any]) -> dict[str, Any] | None:
    """把一张资料图片转成配图候选；地址不可用时返回 None。"""
    url = im.get("imageUrl")
    if not is_usable_image(url):
        return None
    candidate = {**im}
    candidate.setdefault("id", hash_id(url))
    candidate.setdefault("kind", "original")
    candidate.setdefault("caption", im.get("pageTitle") or "")
    candidate.setdefault("siteName", host_of(im.get("pageUrl") or ""))
    candidate.setdefault("credit", build_credit(candidate))
    return candidate


def research_candidates(
    images: list[dict[str, Any]], section: dict[str, Any]
) -> list[dict[str, Any]]:
    """把资料搜集阶段保存的图片转成当前章节的候选图。

    不做数值打分：正文/大纲引用的来源图片排前，其余保持资料阶段的原始顺序。
    """
    cited = set(cited_indexes(section))
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for im in images:
        if not isinstance(im, dict):
            continue
        url = im.get("imageUrl")
        if not is_usable_image(url) or url in seen:
            continue
        seen.add(url)
        candidate = research_image_candidate(im)
        if candidate is not None:
            out.append(candidate)
    out.sort(key=lambda item: 0 if item.get("sourceIndex") in cited else 1)
    return out[: _policy().candidatesPerSection or 6]


async def _extract_for_page(page: dict[str, Any]) -> list[dict[str, Any]]:
    try:
        imgs = await extract_images(page.get("url") or "", limit=4)
        return [
            {**im, "pageSnippet": page.get("snippet"), "pageDate": page.get("date")} for im in imgs
        ]
    except Exception:  # noqa: BLE001
        return []


async def _probe_one(im: dict[str, Any], min_width: int) -> dict[str, Any] | None:
    p = await probe_image(
        im["imageUrl"], min_width=min_width, referer=str(im.get("pageUrl") or "")
    )
    return {**im, **p} if p.get("ok") else None


async def collect_from_pages(
    pages: list[dict[str, Any]], section: dict[str, Any] | None = None
) -> list[dict[str, Any]]:
    del section  # 不再按规则给图片打分，保留参数兼容现有调用
    policy = _policy()
    per = policy.candidatesPerSection or 6

    # 图片搜索结果自带原图地址的直接采用，不再去抓结果页
    direct: list[dict[str, Any]] = []
    page_only: list[dict[str, Any]] = []
    for page in pages:
        image_url = page.get("imageUrl")
        if isinstance(image_url, str) and is_usable_image(image_url):
            direct.append(
                {
                    "imageUrl": image_url,
                    "pageUrl": page.get("url"),
                    "pageTitle": page.get("title"),
                    "pageDate": page.get("date"),
                    "caption": page.get("title") or page.get("snippet") or "",
                    "siteName": page.get("site") or host_of(page.get("url") or image_url),
                }
            )
        else:
            page_only.append(page)

    # 只返回网页地址的结果（百炼/方舟等）并发抓取页面配图
    extracted = await asyncio.gather(*(_extract_for_page(p) for p in page_only[:5]))

    # 同一张图可能出现在多个页面，按图片 URL 去重
    flat: list[dict[str, Any]] = []
    seen: set[str] = set()
    for lst in [direct, *extracted]:
        for im in lst:
            if im["imageUrl"] in seen:
                continue
            seen.add(im["imageUrl"])
            flat.append(im)

    # 并发校验可访问性和尺寸，淘汰死链和小图
    min_width = policy.minWidth or 600
    probed = await asyncio.gather(*(_probe_one(im, min_width) for im in flat[: per * 3]))

    out: list[dict[str, Any]] = []
    for im in probed:
        if not im:
            continue
        candidate: dict[str, Any] = {
            "id": hash_id(im["imageUrl"]),
            "kind": "original",
            "imageUrl": im["imageUrl"],
            "pageUrl": im.get("pageUrl"),
            "pageTitle": im.get("pageTitle"),
            "pageDate": im.get("pageDate"),
            "caption": im.get("caption") or im.get("pageTitle") or "",
            "siteName": im.get("siteName") or host_of(im.get("pageUrl") or ""),
        }
        if "width" in im:
            candidate["width"] = im["width"]
        if "height" in im:
            candidate["height"] = im["height"]
        if "bytes" in im:
            candidate["bytes"] = im["bytes"]
        candidate["credit"] = build_credit(im)
        out.append(candidate)

    return out[: policy.candidatesPerSection or 6]


def build_credit(im: dict[str, Any]) -> dict[str, str]:
    site = im.get("siteName") or host_of(im.get("pageUrl") or "")
    title = im.get("pageTitle") or ""
    return {
        "text": f"图片来源：{site}{f' —《{title}》' if title else ''}",
        "url": im.get("pageUrl") or "",
    }


# ---------- 视觉审核（可选，较慢） ----------


def _suitable_value(value: Any) -> bool | None:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        low = value.strip().lower()
        if low in {"true", "yes", "1", "是", "合适", "通过"}:
            return True
        if low in {"false", "no", "0", "否", "不合适", "不通过"}:
            return False
    return None


_THINK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
# 模型偶尔不按 JSON 输出，用关键词兜底；先判负面词（“不合适”里也含“合适”）
_BAD_WORDS = ("不合适", "不适合", "不建议", "不推荐", "不贴题", "关系不大", "无关")
_GOOD_WORDS = ("建议采用", "推荐采用", "可采用", "可以使用", "合适", "适合", "贴题")


def _parse_vision_reply(text: str) -> dict[str, Any] | None:
    """解析视觉审核回复：优先 JSON，解析不到时按关键词兜底。"""
    raw = _THINK_RE.sub("", text or "")
    m = re.search(r"\{.*\}", raw, re.DOTALL)
    if m:
        try:
            v = json.loads(m.group(0))
        except json.JSONDecodeError:
            v = None
        if isinstance(v, dict):
            suitable = _suitable_value(v.get("suitable"))
            if suitable is not None:
                return {
                    "suitable": suitable,
                    "reason": str(v.get("reason") or ""),
                    "caption": str(v.get("caption") or ""),
                }
    m = re.search(r"suitable\s*[\"']?\s*[:=]\s*[\"']?(true|false)", raw, re.IGNORECASE)
    if m:
        return {"suitable": m.group(1).lower() == "true", "reason": "", "caption": ""}
    if any(word in raw for word in _BAD_WORDS):
        return {"suitable": False, "reason": raw.strip()[:200], "caption": ""}
    if any(word in raw for word in _GOOD_WORDS):
        return {"suitable": True, "reason": raw.strip()[:200], "caption": ""}
    return None


async def _vision_one(
    c: dict[str, Any], section: dict[str, Any], article: dict[str, Any]
) -> dict[str, Any]:
    try:
        comp = await complete(
            "vision",
            system=VISION_SYSTEM,
            prompt=build_vision_prompt(article, section, c),
            images=[c.get("remoteUrl") or c["imageUrl"]],
        )
        parsed = _parse_vision_reply(comp.text or "")
        if not parsed:
            return c
        return {
            **c,
            "visionOk": parsed["suitable"],
            "visionReason": parsed["reason"],
            "caption": parsed["caption"] or c.get("caption"),
        }
    except Exception:  # noqa: BLE001 — 视觉复核失败不影响原候选
        return c


async def vision_rank(
    candidates: list[dict[str, Any]], section: dict[str, Any], article: dict[str, Any]
) -> list[dict[str, Any]]:
    merged = []
    for start in range(0, len(candidates), 3):
        merged.extend(
            await asyncio.gather(
                *(_vision_one(item, section, article) for item in candidates[start : start + 3])
            )
        )
    return sort_candidates(merged)


# ---------- AI 生成兜底 ----------


async def make_illustration(
    section: dict[str, Any], article: dict[str, Any], index: int
) -> dict[str, Any]:
    prompt = build_generated_prompt(section, article)

    img = await generate_image(prompt=prompt, size="1600x900")
    ts = int(time.time() * 1000)
    try:
        local = await download_asset(img["url"], f"illu-{ts}-{index}")
    except Exception:  # noqa: BLE001 — 落盘失败退回远程地址
        local = img["url"]

    return {
        "id": hash_id(local + str(index)),
        "kind": "generated",
        "imageUrl": local,
        "remoteUrl": img["url"],
        "caption": f"示意图：{section.get('heading')}",
        "siteName": "AI 生成",
        "credit": {"text": f"示意图由 {img.get('model')} 生成，非真实照片", "url": ""},
    }
