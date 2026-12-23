"""排版步骤的 Skill：纯确定性合成，不调用任何模型。"""

from __future__ import annotations

from typing import Any

from app.pipeline.layout import THEMES, theme_list
from app.skills.base import build_preview, input_item

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "theme", "label": "主题 key", "type": "string"},
    {"key": "options", "label": "本次排版选项", "type": "object"},
    {"key": "markdown", "label": "排版后 Markdown", "type": "string"},
    {"key": "html", "label": "可预览/导出的 HTML", "type": "string"},
    {"key": "imageCount", "label": "插入图片数", "type": "number"},
    {"key": "words", "label": "全文字数", "type": "number"},
]

MANIFEST: dict[str, Any] = {
    "key": "layout",
    "name": "排版合成",
    "version": "1.1.0",
    "description": "把正文、已选配图、引用来源和封面合成为最终 Markdown 与 HTML。纯规则合成，不调用模型，结果可复现。",
    "step": "layout",
    "runnable": False,
    "requires": ["article"],
    "models": [],
    "outputs": OUTPUT_FIELDS,
}


def _options(params: dict[str, Any]) -> dict[str, Any]:
    raw = params.get("options")
    if not isinstance(raw, dict):
        raw = params
    return {
        "theme": raw.get("theme") or "clean",
        "insertAt": raw.get("insertAt") or "after-first-paragraph",
        "showCredits": raw.get("showCredits") is True,
        "showSources": raw.get("showSources") is True,
        "showContents": raw.get("showContents") is True,
        "showFollow": raw.get("showFollow") is True,
    }


def _chosen_cover(cover: Any) -> dict[str, Any] | None:
    if not isinstance(cover, dict):
        return None
    chosen_id = cover.get("chosenId")
    return next((v for v in cover.get("variants") or [] if v.get("id") == chosen_id), None)


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del project
    article = arts.get("article") if isinstance(arts.get("article"), dict) else None
    illustrations = (
        arts.get("illustrations") if isinstance(arts.get("illustrations"), dict) else None
    )
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None
    cover = _chosen_cover(arts.get("cover"))
    options = _options(params)

    selected_images = [
        s
        for s in (illustrations or {}).get("sections") or []
        if isinstance(s, dict) and s.get("chosenId")
    ]
    sources = (research or {}).get("sources") or []
    theme_label = THEMES.get(options["theme"], {}).get("label", "（未知主题，将回退为简洁白）")

    inputs = [
        input_item(
            "article",
            "正文",
            "上一步产物：正文",
            {
                "title": (article or {}).get("title"),
                "subtitle": (article or {}).get("subtitle"),
                "intro": (article or {}).get("intro"),
                "sectionCount": len((article or {}).get("sections") or []),
                "words": (article or {}).get("words"),
            },
            present=bool(article and article.get("sections")),
            required=True,
            summary=(
                f"{(article or {}).get('title') or '未命名'} · {len((article or {}).get('sections') or [])} 节 · {(article or {}).get('words') or 0} 字"
                if article
                else "尚未生成正文"
            ),
        ),
        input_item(
            "illustrations",
            "已选配图",
            "上一步产物：配图",
            {s.get("sectionId"): s.get("chosenId") for s in selected_images},
            present=bool(selected_images),
            required=False,
            summary=f"{len(selected_images)} 节已选图"
            if selected_images
            else "尚未选图，只排版文字",
        ),
        input_item(
            "cover",
            "已选封面",
            "封面产物",
            cover,
            present=bool(cover),
            required=False,
            summary="已选封面" if cover else "尚未选择封面",
        ),
        input_item(
            "sources",
            "引用来源",
            "资料搜集产物",
            None,
            present=bool(sources),
            required=False,
            summary=f"{len(sources)} 条资料" if sources else "没有资料来源",
            note="开启“文末来源”时使用",
        ),
        input_item(
            "options",
            "排版选项",
            "排版设置 / 本次参数",
            options,
            required=False,
            summary=(
                f"主题：{theme_label} · 图片位置：{options['insertAt']} · "
                f"署名{'开' if options['showCredits'] else '关'} · 来源{'开' if options['showSources'] else '关'} · "
                f"目录{'开' if options['showContents'] else '关'} · 关注引导{'开' if options['showFollow'] else '关'}"
            ),
        ),
    ]

    warnings: list[str] = []
    if not article or not article.get("sections"):
        warnings.append("缺少正文：请先生成正文")
    if options["theme"] not in THEMES:
        warnings.append(f"未知主题 {options['theme']}，会回退为“简洁白”")
    if options["showContents"]:
        warnings.append("目录仅在“青蓝古金（qinglan）”主题下显示")

    notes = [
        "本步不调用任何模型，也不发起网络请求；输入与选项确定后，输出完全可复现。",
        "可用主题：" + " / ".join(f"{t['label']}（{t['key']}）" for t in theme_list()),
    ]
    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=[],
        warnings=warnings,
        params={"options": options},
        notes=notes,
    )
