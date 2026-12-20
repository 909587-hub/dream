"""第 4 步：按章节找配图。

优先真实原图：搜新闻报道页/官网页 → 抓页面里的大图 → 校验可用性 → 打分排序
              →（可选）让视觉模型判断是否真的贴题 → 搜不到再回退 AI 生成示意图。
每节返回**候选列表**，默认选第一张，用户可在界面上换图。
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from typing import Any

from app.model_config import get_config
from app.pipeline.common import js_num_out, js_number, noop, report
from app.providers.image import download_asset, generate_image
from app.providers.llm import complete
from app.providers.scrape import extract_images, host_of, probe_image
from app.providers.search import search

VISION_SYSTEM = """你在为文章章节挑选配图。看图后判断它是否真的贴合章节主题。
只返回 JSON：{"fit": 0-100 的贴合度分数, "reason": "一句话理由", "caption": "适合放在文章里的中文图注"}
评分标准：画面主体与章节主题直接相关得高分；无关的风景、人物特写、纯色块、广告、截图得低分。"""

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
    verify: bool = False,
) -> dict[str, Any]:
    del outline  # 保留旧签名，当前不参与计算
    sections = article.get("sections") or []
    results: list[dict[str, Any]] = []
    degraded = False
    notes: dict[str, None] = {}
    policy = _policy()

    for i, sec in enumerate(sections):
        await report(
            on_progress,
            {
                "stage": "section",
                "index": i,
                "total": len(sections),
                "message": f"正在为第 {i + 1}/{len(sections)} 节找配图：{sec.get('heading')}",
            },
        )

        query = build_query(article, sec)
        try:
            res = await search(query, limit=6, intent="image")
        except Exception:  # noqa: BLE001 — 搜索失败按无结果处理
            res = None
        if res and res.get("degraded"):
            degraded = True
        if res and res.get("note"):
            notes.setdefault(str(res["note"]), None)

        pages = [h for h in ((res or {}).get("hits") or []) if not h.get("placeholder")]
        candidates: list[dict[str, Any]] = []

        if pages:
            await report(
                on_progress,
                {
                    "stage": "scrape",
                    "index": i,
                    "message": f"正在从 {len(pages)} 个页面提取原图…",
                },
            )
            candidates = await collect_from_pages(pages, sec)

        if verify and candidates:
            await report(
                on_progress,
                {"stage": "verify", "index": i, "message": "正在用视觉模型核对配图是否贴题…"},
            )
            candidates = await vision_rank(candidates, sec, article)

        chosen = candidates[0] if candidates else None
        generated: dict[str, Any] | None = None

        if not chosen and policy.fallbackToGenerated is not False:
            await report(
                on_progress,
                {"stage": "generate", "index": i, "message": "未找到合适原图，正在生成示意图…"},
            )
            try:
                generated = await make_illustration(sec, article, i)
            except Exception as e:  # noqa: BLE001
                generated = {"error": str(e) or type(e).__name__}
            if generated and not generated.get("error"):
                chosen = generated
                candidates = [generated]

        results.append(
            {
                "sectionId": sec.get("id"),
                "heading": sec.get("heading"),
                "query": query,
                "chosenId": chosen.get("id") if chosen else None,
                "candidates": candidates,
                "error": "" if chosen else ((generated or {}).get("error") or "未找到可用配图"),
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
            prompt=(
                f"文章：{article.get('title')}\n"
                f"章节：{section.get('heading')}\n"
                f"期望画面：{section.get('imageHint') or '（未指定）'}\n"
                "请判断这张图是否合适。"
            ),
            images=[c["imageUrl"]],
        )
        m = re.search(r"\{.*\}", comp.text or "", re.DOTALL)
        if not m:
            return c
        v = json.loads(m.group(0))
        fit = js_number(v.get("fit"))
        finite = math.isfinite(fit)
        return {
            **c,
            "score": js_num_out(c["score"] + (fit if finite else 0)),
            "visionFit": js_num_out(fit) if finite else None,
            "visionReason": v.get("reason") or "",
            "caption": v.get("caption") or c.get("caption"),
        }
    except Exception:  # noqa: BLE001 — 视觉复核失败不影响原候选
        return c


async def vision_rank(
    candidates: list[dict[str, Any]], section: dict[str, Any], article: dict[str, Any]
) -> list[dict[str, Any]]:
    top = candidates[:4]
    judged = await asyncio.gather(*(_vision_one(c, section, article) for c in top))
    merged = [*judged, *candidates[4:]]
    merged.sort(key=lambda c: c["score"], reverse=True)
    return merged


# ---------- AI 生成兜底 ----------


async def make_illustration(
    section: dict[str, Any], article: dict[str, Any], index: int
) -> dict[str, Any]:
    prompt = (
        "为一篇中文文章绘制章节配图，写实新闻摄影风格，画面干净专业，不要出现任何文字和水印。\n"
        f"文章主题：{article.get('title')}\n"
        f"本节主题：{section.get('heading')}\n"
        f"画面内容：{section.get('imageHint') or section.get('heading')}"
    )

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
