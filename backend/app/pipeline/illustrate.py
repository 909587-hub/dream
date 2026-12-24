"""第 4 步：按章节找配图。

优先真实原图：搜新闻报道页/官网页 → 抓页面里的大图 → 校验可用性 → 打分排序
              → 默认由视觉模型复核，没有达标原图时按章节生成示意图。
自动选图按视觉匹配度筛选，未达到门槛的候选留给用户确认。
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from typing import Any

from app.model_config import get_config
from app.pipeline.common import js_num_out, noop, report
from app.providers.image import download_asset, generate_image
from app.providers.llm import complete, complete_json
from app.providers.scrape import extract_images, host_of, probe_image
from app.providers.search import search

VISION_SYSTEM = """你在为文章章节挑选配图。看图后判断它是否真的贴合章节主题。
只返回 JSON，以下五项各打 0 至 100 分：semantic 正文语义、subject 人物产品事件一致性、quality 清晰度构图、source 来源可信度、time 时间背景一致性。另给 reason（一句具体理由）与 caption（客观中文图注）。
以画面为准，不把网页标题当成图片内容。不确定身份或时间时降低对应分数，广告、装饰图、仅行业相关的泛图不得高分。图表需核对指标、年份和单位。"""

WEIGHTS = {"semantic": 45, "subject": 25, "quality": 15, "source": 10, "time": 5}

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


def cited_pages(section: dict, sources: list) -> list:
    indexes = [int(value) for value in re.findall(r"\[(\d{1,3})\]", section.get("markdown") or "")]
    indexes.extend(value for value in section.get("sourceIndexes") or [] if isinstance(value, int))
    return [
        sources[index]
        for index in dict.fromkeys(indexes)
        if 0 <= index < len(sources)
        and not sources[index].get("placeholder")
        and sources[index].get("url")
    ][:3]


_B36 = "0123456789abcdefghijklmnopqrstuvwxyz"


def _policy() -> Any:
    return get_config().imagePolicy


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
    threshold = max(70, min(100, int(options.get("threshold") or 85)))
    policy = _policy()
    fallback = options.get("fallback", True) is True and policy.fallbackToGenerated is not False
    target = options.get("sectionId")
    generate = options.get("generate") is True
    custom = str(options.get("query") or "").strip()[:160]
    saved = {item["sectionId"]: item for item in (previous or {}).get("sections", [])}
    sections = article.get("sections") or []
    if (target and target not in {item["id"] for item in sections}) or (generate and not target):
        raise ValueError("请选择有效章节")
    reserved = {
        item["imageUrl"]
        for key, old in saved.items()
        for item in old.get("candidates", [])
        if item["id"] == old.get("chosenId")
        and (old.get("locked") or (target and target != key) or item.get("kind") == "uploaded")
    }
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

        terms = [custom] if custom else await search_terms(article, sec)
        pages = [] if custom else cited_pages(sec, sources or [])
        candidates: list[dict[str, Any]] = []
        seen = set(reserved)
        if not custom and images:
            fresh = [
                item for item in research_candidates(images, sec) if item["imageUrl"] not in seen
            ]
            seen.update(item["imageUrl"] for item in fresh)
            if verify and fresh:
                await report(
                    on_progress,
                    {
                        "stage": "verify",
                        "index": i,
                        "message": f"正在审核资料中提取的第 {i + 1} 节候选图（{len(fresh)} 张）…",
                    },
                )
                fresh = await vision_rank(fresh, sec, article)
            candidates.extend(fresh)
            candidates.sort(
                key=lambda item: (item.get("visionFit", -1), item["score"]), reverse=True
            )
        visited = set()
        queries = []
        for term in terms:
            if candidates and (
                not verify or candidates[0].get("visionFit", -1) >= (threshold if fallback else 70)
            ):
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
                    if item["imageUrl"] not in seen
                ]
                if batch
                else []
            )
            seen.update(item["imageUrl"] for item in fresh)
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
            candidates.sort(
                key=lambda item: (item.get("visionFit", -1), item["score"]), reverse=True
            )
            if candidates and (
                not verify or candidates[0].get("visionFit", -1) >= (threshold if fallback else 70)
            ):
                break
        candidates = candidates[: policy.candidatesPerSection or 6]
        chosen = next((item for item in candidates if item.get("visionFit", -1) >= threshold), None)
        if chosen:
            reserved.add(chosen["imageUrl"])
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


def research_candidates(
    images: list[dict[str, Any]], section: dict[str, Any]
) -> list[dict[str, Any]]:
    """把资料搜集阶段保存的图片转成当前章节的候选图并按章节打分。"""
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for im in images:
        if not isinstance(im, dict):
            continue
        url = im.get("imageUrl")
        if not isinstance(url, str) or not re.match(r"^https?:", url) or url in seen:
            continue
        seen.add(url)
        candidate = {**im}
        candidate.setdefault("id", hash_id(url))
        candidate.setdefault("kind", "original")
        candidate.setdefault("caption", im.get("pageTitle") or "")
        candidate.setdefault("siteName", host_of(im.get("pageUrl") or ""))
        candidate.setdefault("credit", build_credit(candidate))
        candidate["score"] = score_candidate(candidate, section)
        out.append(candidate)
    out.sort(key=lambda item: item["score"], reverse=True)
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
    p = await probe_image(im["imageUrl"], min_width=min_width)
    return {**im, **p} if p.get("ok") else None


async def collect_from_pages(
    pages: list[dict[str, Any]], section: dict[str, Any]
) -> list[dict[str, Any]]:
    policy = _policy()
    per = policy.candidatesPerSection or 6

    # 并发抓取各个页面的图
    extracted = await asyncio.gather(*(_extract_for_page(p) for p in pages[:5]))

    # 同一张图可能出现在多个页面，按图片 URL 去重
    flat: list[dict[str, Any]] = []
    seen: set[str] = set()
    for lst in extracted:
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
        candidate["score"] = score_candidate(im, section)
        candidate["credit"] = build_credit(im)
        out.append(candidate)

    out.sort(key=lambda c: c["score"], reverse=True)
    return out[: policy.candidatesPerSection or 6]


def score_candidate(im: dict[str, Any], section: dict[str, Any]) -> int | float:
    policy = _policy()
    score: int | float = im.get("score") or 0

    # 权威站点加权——这正是"新闻报道、官网原图"的核心诉求
    host = host_of(im.get("pageUrl") or "")
    trusted = policy.trustedDomainHint or []
    if any(host.endswith(d) for d in trusted):
        score += 60
    if re.search(r"\.(gov|edu)(\.[a-z]{2})?$", host):
        score += 40

    # 有图注的通常是正文配图，不是装饰图
    caption = im.get("caption") or ""
    if caption and len(caption) > 8:
        score += 25

    # 画面越大越可能是正文主图
    width = im.get("width")
    height = im.get("height")
    if width:
        if width >= 1600:
            score += 30
        elif width >= 1000:
            score += 18
        elif width >= 700:
            score += 8

    # 横图更适合文章配图
    if width and height:
        ratio = width / height
        if 1.2 <= ratio <= 2.2:
            score += 15
        elif ratio < 0.7:
            score -= 15

    # 图注/标题与章节关键词重合
    text = f"{im.get('caption') or ''} {im.get('pageTitle') or ''}"
    for kw in keywords(section):
        if len(kw) >= 2 and kw in text:
            score += 10

    return score


def keywords(section: dict[str, Any]) -> list[str]:
    src = f"{section.get('heading') or ''} {section.get('imageHint') or ''}"
    found = re.findall(r"[\u4e00-\u9fa5]{2,6}", src) + re.findall(r"[A-Za-z][A-Za-z0-9]{2,}", src)
    return found[:12]


def build_credit(im: dict[str, Any]) -> dict[str, str]:
    site = im.get("siteName") or host_of(im.get("pageUrl") or "")
    title = im.get("pageTitle") or ""
    return {
        "text": f"图片来源：{site}{f' —《{title}》' if title else ''}",
        "url": im.get("pageUrl") or "",
    }


# ---------- 视觉复核（可选，较慢） ----------


async def _vision_one(
    c: dict[str, Any], section: dict[str, Any], article: dict[str, Any]
) -> dict[str, Any]:
    try:
        comp = await complete(
            "vision",
            system=VISION_SYSTEM,
            prompt=build_vision_prompt(article, section, c),
            images=[c["imageUrl"]],
        )
        m = re.search(r"\{.*\}", comp.text or "", re.DOTALL)
        if not m:
            return c
        v = json.loads(m.group(0))
        if all(key in v for key in WEIGHTS):
            scores = {key: float(v[key]) for key in WEIGHTS}
            if not all(0 <= value <= 100 for value in scores.values()):
                return c
            fit = round(sum(scores[key] * weight for key, weight in WEIGHTS.items()) / 100)
            if min(scores["semantic"], scores["subject"]) < 50:
                fit = min(fit, 49)
        else:
            fit = float(v["fit"])
        if not 0 <= fit <= 100:
            return c
        return {
            **c,
            "visionFit": js_num_out(fit),
            "visionReason": v.get("reason") or "",
            "caption": v.get("caption") or c.get("caption"),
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
    merged.sort(key=lambda item: (item.get("visionFit", -1), item["score"]), reverse=True)
    return merged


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
        "score": 0,
        "credit": {"text": f"示意图由 {img.get('model')} 生成，非真实照片", "url": ""},
    }
