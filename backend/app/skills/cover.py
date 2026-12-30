"""封面步骤的 Skill：文本模型提炼画面创意，图片模型生成封面变体。"""

from __future__ import annotations

from typing import Any

from app.pipeline.cover import (
    BRIEF_SYSTEM,
    JUDGE_SYSTEM,
    STYLES,
    build_cover_brief_prompt,
    build_judge_prompt,
    build_prompt,
    cover_settings,
    pick_materials,
)
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {
        "key": "brief",
        "label": "画面创意",
        "type": "object",
        "description": "event、company、people、tool、concept、subject、scene、palette、mood、negative、evidence、needsText、keyInfo",
    },
    {"key": "prompt", "label": "实际提交给图片模型的提示词", "type": "string"},
    {"key": "style", "label": "风格 key", "type": "string"},
    {"key": "font", "label": "叠加文字字体 key", "type": "string"},
    {"key": "textTheme", "label": "叠加文字配色主题", "type": "string"},
    {"key": "textMode", "label": "封面文字策略", "type": "string"},
    {"key": "size", "label": "尺寸", "type": "string"},
    {"key": "materials", "label": "参考图 URL 列表", "type": "string[]"},
    {
        "key": "variants",
        "label": "封面变体",
        "type": "array",
        "description": "id、imageUrl、remoteUrl、size、model、judge、overlay / error",
    },
    {"key": "chosenId", "label": "默认选中变体", "type": "string"},
    {"key": "error", "label": "失败原因", "type": "string"},
]

MANIFEST: dict[str, Any] = {
    "key": "cover",
    "name": "生成封面",
    "version": "1.6.0",
    "description": "先让文本模型读完正文提炼画面创意，再把创意、风格、文中真实原图与资料图片素材一起交给图片模型生成 1-4 张纯图封面变体；出图后由视觉模型看图审核是否吸引眼球、是否与标题正文匹配，再决定是否用 Pillow 叠加关键信息文字和装饰；定稿后自动重排一次。",
    "step": "cover",
    "runnable": True,
    "requires": ["article"],
    "models": [
        {"role": "outline", "purpose": "阅读正文，提炼封面画面创意"},
        {"role": "image", "purpose": "按创意和参考图生成封面变体"},
        {"role": "vision", "purpose": "看图审核封面，决定是否叠加文字和装饰"},
    ],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del project
    article = arts.get("article") if isinstance(arts.get("article"), dict) else None
    illustrations = (
        arts.get("illustrations") if isinstance(arts.get("illustrations"), dict) else None
    )
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None
    outline = arts.get("outline") if isinstance(arts.get("outline"), dict) else None
    article_type = str((outline or {}).get("articleType") or "")
    raw = params.get("options")
    if not isinstance(raw, dict):
        raw = params
    settings = cover_settings(raw)
    materials = pick_materials(illustrations, research) if settings["useMaterials"] else []
    count = settings["count"]
    count_display: int | float = int(count) if float(count).is_integer() else count

    inputs = [
        input_item(
            "article",
            "正文",
            "上一步产物：正文",
            {
                "title": (article or {}).get("title"),
                "subtitle": (article or {}).get("subtitle"),
                "sections": [
                    {"heading": s.get("heading"), "excerpt": s.get("markdown", "")[:200]}
                    for s in (article or {}).get("sections") or []
                ],
            },
            present=bool(article),
            required=True,
            summary=(
                f"{(article or {}).get('title') or '未命名'} · {len((article or {}).get('sections') or [])} 节"
                if article
                else "尚未生成正文"
            ),
            note="每节正文截取前 400 字，合计最多 6000 字进入“提炼画面创意”提示词",
        ),
        input_item(
            "illustrations",
            "封面参考图",
            "配图产物（真实原图）+ 资料图片素材",
            materials,
            present=bool(materials),
            required=False,
            summary=(
                f"{len(materials)} 张真实原图会作为参考图（最多 3 张）"
                if materials
                else (
                    "已关闭参考图"
                    if not settings["useMaterials"]
                    else "没有选中的真实原图，不会附带参考图"
                )
            ),
            note="优先用文中选中的真实原图，不足时用资料搜集阶段保存的图片补齐；AI 示意图和上传图不会作为参考图",
        ),
        input_item(
            "options",
            "封面设置",
            "封面参数",
            {
                "style": settings["styleKey"],
                "styleLabel": settings["style"]["label"],
                "font": settings["fontRequested"],
                "size": settings["size"],
                "count": count_display,
                "extra": settings["extra"],
                "useMaterials": settings["useMaterials"],
            },
            required=False,
            summary=(
                f"风格：{settings['style']['label']} · 字体：{settings['fontRequested']} · 文字与装饰由视觉模型看图判断 · {settings['size']} · 生成 {count_display} 张"
                + (f" · 额外要求：{settings['extra']}" if settings["extra"] else "")
            ),
        ),
    ]

    calls: list[dict[str, Any]] = []
    warnings: list[str] = []
    if not article:
        return build_preview(
            MANIFEST,
            inputs=inputs,
            calls=calls,
            warnings=["缺少正文：请先生成正文"],
            notes=["没有正文时不会提交任何模型请求。"],
        )

    calls.append(
        model_call(
            "brief",
            "读正文，提炼封面创意",
            "outline",
            system=BRIEF_SYSTEM,
            prompt=build_cover_brief_prompt(article, settings, article_type),
            output_fields=[
                {"key": "event", "label": "具体事件", "type": "string"},
                {"key": "company", "label": "公司/机构", "type": "string"},
                {"key": "people", "label": "人物", "type": "string"},
                {"key": "tool", "label": "工具/产品/技术", "type": "string"},
                {"key": "concept", "label": "核心视觉创意", "type": "string"},
                {"key": "subject", "label": "画面主体", "type": "string"},
                {"key": "scene", "label": "环境、构图、视角", "type": "string"},
                {"key": "palette", "label": "主色调", "type": "string"},
                {"key": "mood", "label": "情绪氛围", "type": "string"},
                {"key": "negative", "label": "禁止出现的内容", "type": "string"},
                {"key": "evidence", "label": "正文依据", "type": "string"},
                {"key": "style", "label": "按体裁选出的封面风格 key", "type": "string"},
                {"key": "needsText", "label": "初步判断是否需要文字", "type": "boolean"},
                {"key": "keyInfo", "label": "封面关键信息", "type": "string"},
            ],
            note="失败时会退回以文章标题为画面的兜底创意。",
        )
    )
    has_ref = bool(materials)
    image_prompt_preview = build_prompt(
        brief={
            "concept": "（运行时由“提炼封面创意”返回）",
            "subject": "（运行时生成）",
            "scene": "（运行时生成）",
            "palette": "",
            "mood": "",
            "negative": "",
        },
        style=settings["style"],
        has_ref=has_ref,
        needs_text=False,
    )
    calls.append(
        model_call(
            "image",
            "生成封面图",
            "image",
            kind="image",
            prompt=image_prompt_preview,
            size=settings["size"],
            output_format="图片",
            note=(
                f"调用 {count_display} 次：第 1 张用下方提示词，第 2 张起在末尾追加“换一个不同的构图与视角。”；"
                f"{'附带 ' + str(len(materials)) + ' 张参考图' if has_ref else '不带参考图'}。"
                "提示词中的创意字段（含色调、氛围、negative）会在运行时由文本模型返回后填入。"
                "图片模型只生成纯图，不在画面里画文字。"
            ),
        )
    )
    calls.append(
        model_call(
            "judge",
            "看图审核封面",
            "vision",
            kind="vision",
            system=JUDGE_SYSTEM,
            prompt=build_judge_prompt(
                article,
                {
                    "event": "（运行时由“提炼封面创意”返回）",
                    "company": "（运行时生成）",
                    "people": "（运行时生成）",
                    "tool": "（运行时生成）",
                    "concept": "（运行时由“提炼封面创意”返回）",
                    "subject": "（运行时生成）",
                    "evidence": "（运行时生成）",
                    "keyInfo": "（运行时生成）",
                },
            ),
            output_fields=[
                {"key": "attractive", "label": "吸引力（0-10）", "type": "number"},
                {"key": "eyeCatching", "label": "吸睛/点击潜力（0-10）", "type": "number"},
                {"key": "matchContent", "label": "与标题正文匹配度（0-10）", "type": "number"},
                {"key": "needsText", "label": "是否需要叠加文字和装饰", "type": "boolean"},
                {"key": "textTheme", "label": "文字配色主题", "type": "string"},
                {"key": "keyInfo", "label": "叠加的关键信息", "type": "string"},
                {"key": "reason", "label": "判断依据", "type": "string"},
            ],
            note=(
                f"每张横版封面生成后调用一次（1:1 转发卡片不调用也不叠字）；默认保持纯图片，"
                "只有视觉模型判断画面本身表达不了核心信息时才由 Pillow 叠加 keyInfo，并按模型选出的主题"
                "（textTheme 为 auto 时采用模型选择，否则回退轮换）绘制遮罩、文字配色和装饰元素；审核失败退回纯图。"
            ),
        )
    )

    requested_style = str(raw.get("style") or "").strip()
    if requested_style and requested_style not in STYLES and requested_style != "auto":
        warnings.append(f"未知封面风格 {requested_style}，已回退为“杂志插画”")
    if settings["styleKey"] == "auto":
        warnings.append("封面风格按文章体裁自动匹配：文本模型读完正文后选择 photo/editorial/tech/minimal")
    if settings["useMaterials"] and not materials:
        warnings.append("已开启参考图，但当前没有选中的真实原图可作为参考")
    warnings.append("生成封面后，如果已有排版，会按新封面自动重排一次（保留原主题）")

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        params={**settings, "style": settings["styleKey"], "count": count_display},
        notes=["实际提交给图片模型的最终提示词保存在产物的 prompt 字段中。"],
    )
