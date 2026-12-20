"""Playwright E2E 专用的后端入口：真实 FastAPI + 真实数据库/任务/SSE/排版/导出，
只把六步流水线里的「会调外部模型和搜索」的函数替换成确定性的假数据。

启动方式见 frontend/e2e/server.sh（独立 DATA_DIR、独立端口 8011、不碰 data/ 与任何密钥）。
"""

from __future__ import annotations

import asyncio
import os
import tempfile
from typing import Any

# 必须在导入 app.* 之前设置：settings 在导入时读取环境变量
os.environ.setdefault("DATA_DIR", tempfile.mkdtemp(prefix="dream-e2e-"))
os.environ.setdefault("ARK_API_KEY", "e2e-dummy-key")

from app.main import create_app  # noqa: E402
from app.pipeline import content as content_pipeline  # noqa: E402
from app.pipeline import cover as cover_pipeline  # noqa: E402
from app.pipeline import illustrate as illustrate_pipeline  # noqa: E402
from app.pipeline import outline as outline_pipeline  # noqa: E402
from app.pipeline import research as research_pipeline  # noqa: E402
from app.pipeline.common import noop, report  # noqa: E402
from app.settings import get_settings  # noqa: E402


def _write_assets() -> None:
    assets = get_settings().data_dir / "assets"
    assets.mkdir(parents=True, exist_ok=True)

    def svg(label: str, color: str, w: int = 1200, h: int = 800) -> str:
        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" '
            f'viewBox="0 0 {w} {h}"><rect width="100%" height="100%" fill="{color}"/>'
            f'<text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" '
            f'font-size="64" fill="#ffffff">{label}</text></svg>'
        )

    colors = ["#2563eb", "#0f766e", "#b45309", "#7c3aed", "#be123c", "#334155"]
    for i, color in enumerate(colors, start=1):
        (assets / f"e2e-img-{i}.svg").write_text(svg(f"E2E 配图 {i}", color), encoding="utf-8")
    for i, color in enumerate(["#1e3a8a", "#155e75", "#92400e", "#4c1d95"], start=1):
        (assets / f"e2e-cover-{i}.svg").write_text(
            svg(f"E2E 封面 {i}", color, 2048, 1152), encoding="utf-8"
        )


_write_assets()


# ---------- 第 1 步：资料 ----------


async def fake_research(topic: str, notes: str = "", on_progress: Any = noop) -> dict[str, Any]:
    del notes
    if "fail" in topic:
        await report(on_progress, {"stage": "angles", "message": "正在拆解检索角度…"})
        await asyncio.sleep(0.1)
        raise RuntimeError("E2E 模拟失败：搜索服务不可用")
    delay = 0.8 if "slow" in topic else 0.2
    await report(on_progress, {"stage": "angles", "message": "正在拆解检索角度…"})
    await asyncio.sleep(delay)
    await report(
        on_progress, {"stage": "search", "message": "正在并发检索资料…", "index": 0, "total": 2}
    )
    await asyncio.sleep(delay)
    await report(
        on_progress, {"stage": "digest", "message": "正在归纳资料包…", "index": 1, "total": 2}
    )
    await asyncio.sleep(delay)

    sources = [
        {
            "title": "算力租赁价格半年走势分析",
            "url": "https://example.com/news/1",
            "snippet": "过去两个季度，推理算力租赁价格下降明显，训练算力仍然紧俏。",
            "site": "example.com",
            "date": "2026-03-01",
            "angle": "成本结构",
            "index": 0,
        },
        {
            "title": "国产 AI 芯片发布会实录",
            "url": "https://example.com/news/2",
            "snippet": "新一代推理芯片发布，厂商公布了大模型推理的每 token 成本。",
            "site": "example.com",
            "date": "2026-03-08",
            "angle": "竞争格局",
            "index": 1,
        },
        {
            "title": "云厂商资本开支继续上行",
            "url": "https://example.com/news/3",
            "snippet": "多家云厂商上调年度资本开支，主要用于数据中心与加速卡采购。",
            "site": "example.com",
            "date": "2026-03-12",
            "angle": "竞争格局",
            "index": 2,
        },
    ]
    digest = {
        "summary": f"围绕「{topic}」，现有资料集中在成本结构、竞争格局两个方向，可以支撑一篇解释性报道。",
        "angles": ["成本结构", "竞争格局"],
        "facts": [
            {"point": "推理算力租赁价格连续两个季度下降。", "sourceIndex": 0},
            {"point": "新一代国产推理芯片公布了每 token 推理成本。", "sourceIndex": 1},
            {"point": "多家云厂商上调了年度资本开支。", "sourceIndex": 2},
        ],
        "quotes": [
            {
                "text": "价格战打的不是芯片单价，而是每 token 的综合成本。",
                "speaker": "某数据中心分析师",
                "sourceIndex": 1,
            },
        ],
        "gaps": ["缺少头部厂商的毛利率数据"],
    }
    return {
        "topic": topic,
        "angles": ["成本结构", "竞争格局"],
        "sources": sources,
        "digest": digest,
        "degraded": False,
        "note": "",
    }


# ---------- 第 2 步：大纲 ----------


async def fake_outline(
    topic: str, research: dict[str, Any] | None = None, requirements: dict[str, Any] | None = None
) -> dict[str, Any]:
    del research
    requirements = requirements or {}
    words = int(requirements.get("words") or 2000)
    await asyncio.sleep(0.15)
    return {
        "title": topic,
        "subtitle": "从成本结构看价格战的来龙去脉",
        "angle": "解释价格战背后的算力成本账",
        "audience": "泛科技读者",
        "tone": requirements.get("style") or "专业、克制",
        "targetWords": words,
        "sections": [
            {
                "id": "s1",
                "heading": "价格战怎么打起来的",
                "summary": "梳理过去半年的降价节奏与参与者",
                "points": ["价格下降的时间线", "主要参与者的动作"],
                "sourceIndexes": [0, 2],
                "imageHint": "芯片发布会舞台",
                "wordBudget": max(200, words // 2),
            },
            {
                "id": "s2",
                "heading": "算力成本怎么算",
                "summary": "拆解训练与推理两类算力的成本结构",
                "points": ["训练算力", "推理算力"],
                "sourceIndexes": [1],
                "imageHint": "数据中心机房",
                "wordBudget": max(200, words // 2),
            },
        ],
    }


# ---------- 第 3 步：正文 ----------


async def fake_content(
    outline: dict[str, Any],
    research: dict[str, Any] | None = None,
    on_progress: Any = noop,
) -> dict[str, Any]:
    del research
    o_sections = outline.get("sections") or []
    sections: list[dict[str, Any]] = []
    for i, s in enumerate(o_sections):
        await report(
            on_progress,
            {
                "stage": "write",
                "message": f"正在撰写：{s.get('heading')}",
                "index": i,
                "total": len(o_sections),
            },
        )
        await asyncio.sleep(0.2)
        markdown = (
            f"## {s.get('heading')}\n\n"
            f"这是「{s.get('heading')}」的第一段正文，用来说明**核心观点**并引用资料 [0]。\n\n"
            f"这是第二段正文，补充更多细节与数据，让版面里有足够的段落来插入配图。"
        )
        sections.append(
            {
                "id": s.get("id"),
                "heading": s.get("heading"),
                "markdown": markdown,
                "words": content_pipeline.count_words(markdown),
                "imageHint": s.get("imageHint"),
                "sourceIndexes": s.get("sourceIndexes") or [],
            }
        )
    markdown = "\n\n".join(sec["markdown"] for sec in sections)
    return {
        "title": outline.get("title"),
        "subtitle": outline.get("subtitle"),
        "sections": sections,
        "markdown": markdown,
        "words": content_pipeline.count_words(markdown),
    }


# ---------- 第 4 步：配图 ----------


async def fake_illustrate(
    article: dict[str, Any],
    outline: dict[str, Any] | None = None,
    on_progress: Any = noop,
    verify: bool = False,
) -> dict[str, Any]:
    del outline
    sections = article.get("sections") or []
    results: list[dict[str, Any]] = []
    for i, sec in enumerate(sections):
        await report(
            on_progress,
            {
                "stage": "illustrate",
                "message": f"正在为「{sec.get('heading')}」找图",
                "index": i,
                "total": len(sections),
            },
        )
        await asyncio.sleep(0.2)
        sid = str(sec.get("id"))
        img_no = (i % 6) + 1
        candidates = [
            {
                "id": f"cand-{sid}-0",
                "kind": "original",
                "imageUrl": f"/assets/e2e-img-{img_no}.svg",
                "remoteUrl": "https://example.com/img/0.jpg",
                "pageUrl": "https://example.com/news/1",
                "pageTitle": "算力租赁价格半年走势分析",
                "caption": f"{sec.get('heading')}：现场原图一",
                "siteName": "example.com",
                "width": 1200,
                "height": 800,
                "bytes": 2048,
                "score": 120,
                "credit": {"text": "图：example.com", "url": "https://example.com/news/1"},
                "visionFit": 88 if verify else None,
                "visionReason": "画面与章节主题相关" if verify else "",
            },
            {
                "id": f"cand-{sid}-1",
                "kind": "original",
                "imageUrl": f"/assets/e2e-img-{((img_no + 1) % 6) + 1}.svg",
                "remoteUrl": "https://example.com/img/1.jpg",
                "pageUrl": "https://example.com/news/2",
                "pageTitle": "国产 AI 芯片发布会实录",
                "caption": f"{sec.get('heading')}：现场原图二",
                "siteName": "example.com",
                "width": 1280,
                "height": 720,
                "bytes": 2048,
                "score": 100,
                "credit": {"text": "图：example.com", "url": "https://example.com/news/2"},
                "visionFit": 76 if verify else None,
                "visionReason": "画面基本贴题" if verify else "",
            },
            {
                "id": f"cand-{sid}-2",
                "kind": "generated",
                "imageUrl": f"/assets/e2e-img-{((img_no + 2) % 6) + 1}.svg",
                "caption": "AI 生成示意图",
                "siteName": "",
                "width": 1200,
                "height": 800,
                "score": 0,
                "credit": {"text": "AI 生成示意图", "url": ""},
            },
        ]
        results.append(
            {
                "sectionId": sid,
                "heading": sec.get("heading"),
                "query": f"{sec.get('imageHint') or sec.get('heading')} 现场图",
                "chosenId": candidates[0]["id"],
                "candidates": candidates,
            }
        )
    return {"sections": results, "degraded": False, "note": ""}


# ---------- 第 6 步：封面 ----------


async def fake_cover(
    article: dict[str, Any],
    illustrations: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    on_progress: Any = noop,
) -> dict[str, Any]:
    options = options or {}
    count = min(max(int(options.get("count") or 2), 1), 4)
    style = str(options.get("style") or "editorial")
    size = str(options.get("size") or "2048x1152")
    await report(on_progress, {"stage": "brief", "message": "正在读正文、提炼封面创意…"})
    await asyncio.sleep(0.2)

    materials: list[str] = []
    if options.get("useMaterials") is not False:
        for s in (illustrations or {}).get("sections") or []:
            c = next(
                (x for x in s.get("candidates") or [] if x.get("id") == s.get("chosenId")), None
            )
            if c and c.get("kind") == "original":
                materials.append(str(c.get("imageUrl")))

    variants: list[dict[str, Any]] = []
    for i in range(1, count + 1):
        await report(
            on_progress,
            {
                "stage": "image",
                "message": f"正在生成第 {i}/{count} 张封面…",
                "index": i - 1,
                "total": count,
            },
        )
        await asyncio.sleep(0.2)
        variants.append(
            {
                "id": f"v{i}",
                "imageUrl": f"/assets/e2e-cover-{i}.svg",
                "size": size,
                "model": "e2e-fake-image",
            }
        )

    return {
        "brief": {
            "concept": "用一台机柜和一条下降曲线讲清价格战",
            "subject": "数据中心机柜与算力价格曲线",
            "scene": "正面平视，主体居中偏左",
            "palette": "深蓝与冷白",
            "mood": "克制、理性",
            "negative": "人物特写、夸张光效",
        },
        "prompt": f"{article.get('title')} — 封面提示词（E2E 假数据）",
        "style": style,
        "size": size,
        "materials": materials,
        "variants": variants,
        "chosenId": None,
        "error": "",
    }


research_pipeline.run_research = fake_research
outline_pipeline.run_outline = fake_outline
content_pipeline.run_content = fake_content
illustrate_pipeline.run_illustrate = fake_illustrate
cover_pipeline.run_cover = fake_cover

app = create_app(retry_base_delay=0.05, poll_interval=0.05)
