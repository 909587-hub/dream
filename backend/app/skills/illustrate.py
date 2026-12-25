"""配图步骤的 Skill：按章节搜图、视觉复核、必要时生成 AI 示意图。"""

from __future__ import annotations

from typing import Any

from app.model_config import get_config
from app.pipeline.illustrate import (
    SEARCH_TERMS_SYSTEM,
    VISION_SYSTEM,
    build_generated_prompt,
    build_search_terms_prompt,
    build_vision_prompt,
)
from app.skills.base import build_preview, input_item, model_call, search_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {
        "key": "sections",
        "label": "各节配图结果",
        "type": "array",
        "description": "sectionId、heading、query、chosenId、candidates[]、error",
    },
    {"key": "degraded", "label": "是否降级", "type": "boolean"},
    {"key": "note", "label": "降级说明", "type": "string"},
]

MANIFEST: dict[str, Any] = {
    "key": "illustrate",
    "name": "寻找/生成配图",
    "version": "1.3.0",
    "description": "逐节为文章配图：优先复用资料搜集阶段保存的图片素材，不合适时再提取检索词并搜索新闻页/官网，抓取并校验图片；可选视觉审核判断是否合适；没有合适原图时可按章节生成 AI 示意图。",
    "step": "illustrate",
    "runnable": True,
    "requires": ["article"],
    "models": [
        {"role": "outline", "purpose": "为章节提取中英文检索词"},
        {"role": "vision", "purpose": "逐张审核候选图与章节的贴合度"},
        {"role": "image", "purpose": "没有原图时生成章节示意图"},
    ],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del project
    article = arts.get("article") if isinstance(arts.get("article"), dict) else None
    previous = arts.get("illustrations") if isinstance(arts.get("illustrations"), dict) else None
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None

    policy = get_config().imagePolicy
    verify = bool(params.get("verify", True))
    fallback = params.get("fallback", True) is True and policy.fallbackToGenerated is not False
    target = params.get("sectionId")
    generate = params.get("generate") is True
    custom = str(params.get("query") or "").strip()[:160]

    sections = (article or {}).get("sections") or []
    target_section = next((s for s in sections if s.get("id") == target), None)
    focus = target_section or (sections[0] if sections else {})
    locked = [
        s.get("sectionId")
        for s in (previous or {}).get("sections") or []
        if isinstance(s, dict) and s.get("locked")
    ]

    inputs = [
        input_item(
            "article",
            "正文",
            "上一步产物：正文",
            {
                "title": (article or {}).get("title"),
                "sections": [
                    {
                        "id": s.get("id"),
                        "heading": s.get("heading"),
                        "imageHint": s.get("imageHint") or "",
                        "words": s.get("words"),
                    }
                    for s in sections
                ],
            },
            present=bool(article and sections),
            required=True,
            summary=(
                f"{(article or {}).get('title') or '未命名'} · {len(sections)} 节"
                if article
                else "尚未生成正文"
            ),
            note="每节按 imageHint 与正文生成检索词；已锁定章节会跳过",
        ),
        input_item(
            "options",
            "本次参数",
            "配图设置 / 任务参数",
            {
                "verify": verify,
                "fallback": fallback,
                "generate": generate,
                "sectionId": target,
                "query": custom,
            },
            required=False,
            summary=(
                f"视觉审核{'开' if verify else '关'} · "
                f"{'自动生成示意图' if fallback else '不生成示意图'}"
                + (f" · 仅处理章节 {target}" if target else "")
                + (" · 直接生成" if generate else "")
            ),
        ),
        input_item(
            "imagePolicy",
            "全局配图策略",
            "config/models.json · imagePolicy",
            policy.model_dump(exclude_none=True),
            required=False,
            summary=(
                f"每节最多 {policy.candidatesPerSection} 个候选 · 最小宽度 {policy.minWidth}px"
                + (f" · 已锁定 {len(locked)} 节" if locked else "")
            ),
        ),
        input_item(
            "sources",
            "正文引用来源页",
            "资料搜集产物",
            None,
            present=bool(research and research.get("sources")),
            required=False,
            summary=f"{len((research or {}).get('sources') or [])} 条资料可作为优先抓图页面",
            note="正文 [n] 引用与大纲 sourceIndexes 对应的页面会优先抓取图片",
        ),
        input_item(
            "researchImages",
            "资料图片素材",
            "资料搜集产物",
            None,
            present=bool(research and research.get("images")),
            required=False,
            summary=f"{len((research or {}).get('images') or [])} 张资料图片会先参与本节候选与视觉审核",
            note="资料阶段已保存的图片优先作为候选，没有合适图片时再按检索词搜图；自定义检索词或直接生成时不使用",
        ),
    ]

    calls: list[dict[str, Any]] = []
    warnings: list[str] = []
    notes: list[str] = [
        "候选图不做数值打分：先使用资料搜集阶段保存的图片，正文/大纲引用的来源图片排前；"
        "需要时再用检索词搜索页面抓图。",
        "视觉审核只判断是否合适（suitable=true/false）并给出理由与图注，不给图片打分。",
    ]

    if not article or not sections:
        return build_preview(
            MANIFEST,
            inputs=inputs,
            calls=calls,
            warnings=["缺少正文：请先生成正文"],
            notes=["没有正文时不会提交任何搜索或模型请求。"],
        )

    if target and not target_section:
        warnings.append(f"目标章节 {target} 不在正文中")

    if custom:
        notes.append(f"已填写自定义检索词「{custom}」，本次不会调用“提取检索词”模型。")
    elif not generate:
        calls.append(
            model_call(
                "terms",
                "为章节提取检索词",
                "outline",
                system=SEARCH_TERMS_SYSTEM,
                prompt=build_search_terms_prompt(article, focus),
                output_fields=[
                    {"key": "zh", "label": "中文检索词", "type": "string"},
                    {"key": "en", "label": "英文检索词", "type": "string"},
                ],
                note=(
                    f"资料图片不存在或不合适时才会调用，最多 {len(sections)} 节；以下为"
                    f"{'目标章节' if target_section else '第 1 节'}「{focus.get('heading')}」的提示词。"
                    "返回为空或失败时退回使用画面建议作为检索词。"
                ),
            )
        )
        calls.append(
            search_call(
                "按检索词搜索页面",
                "（每节最多 2 组检索词：中文 + 英文，再追加画面建议与“官方图片”）",
                limit=6,
                intent="image",
                note="从搜索结果页抓取正文大图，校验可访问性与最小宽度；未达阈值会换词重搜。",
            )
        )

    if verify and not generate:
        calls.append(
            model_call(
                "vision",
                "视觉审核候选图",
                "vision",
                kind="vision",
                system=VISION_SYSTEM,
                prompt=build_vision_prompt(
                    article,
                    focus,
                    {
                        "pageUrl": "（运行时填入候选图所在页面 URL）",
                        "pageTitle": "（运行时填入页面标题）",
                        "pageDate": "（运行时填入页面日期）",
                    },
                ),
                output_fields=[
                    {"key": "suitable", "label": "是否合适", "type": "boolean"},
                    {"key": "reason", "label": "具体理由", "type": "string"},
                    {"key": "caption", "label": "客观图注", "type": "string"},
                ],
                note="每张候选图都要连同图片一起提交给视觉模型；审核通过的首张图片自动选用，否则留给人工确认或兜底生成。",
            )
        )
    elif not verify and not generate:
        notes.append("未开启视觉审核：不会调用 vision 模型，原图需手动确认。")
    elif verify:
        notes.append("直接生成模式：不搜索、不调用视觉审核，直接为选定章节生成示意图。")

    if generate or fallback:
        calls.append(
            model_call(
                "image",
                "生成 AI 示意图",
                "image",
                kind="image",
                prompt=build_generated_prompt(focus, article),
                size="1600x900",
                output_format="图片",
                note=(
                    "仅为选定章节生成。"
                    if generate
                    else (
                        "章节没有原图或视觉审核均不合适时触发，作为兜底生成；"
                        "以下为第 1 节/目标节的提示词示例。"
                    )
                ),
            )
        )
    else:
        notes.append("未开启自动生成示意图：找不到合适原图时只保留候选供人工选择。")

    warnings.append(
        "实际提交的视觉审核与生图次数取决于运行时找到的候选图；"
        f"{'开启' if verify else '关闭'}视觉审核、{'开启' if fallback else '关闭'}自动兜底。"
    )
    if locked:
        notes.append(
            f"已锁定 {len(locked)} 节（{', '.join(str(x) for x in locked)}），这些章节不会重新搜索或生成。"
        )

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        params={
            "verify": verify,
            "fallback": fallback,
            "sectionId": target,
            "generate": generate,
            "query": custom,
        },
        warnings=warnings,
        notes=notes,
    )
