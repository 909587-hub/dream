"""正文步骤的 Skill：整篇一次生成，保证全文连贯；生成后不自动审读或修订。"""

from __future__ import annotations

from typing import Any

from app.pipeline.author import with_author_override
from app.pipeline.article_types import article_type_label
from app.pipeline.content import build_author_context, build_content_prompt, content_system
from app.pipeline.materials import content_source_indexes
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "title", "label": "文章标题", "type": "string"},
    {"key": "subtitle", "label": "副标题", "type": "string"},
    {"key": "intro", "label": "前言", "type": "string"},
    {
        "key": "sections",
        "label": "章节正文",
        "type": "array",
        "description": "每节含 id、heading、markdown、words、imageHint、sourceIndexes",
    },
    {"key": "markdown", "label": "全文 Markdown", "type": "string"},
    {"key": "words", "label": "全文字数", "type": "number"},
]

MANIFEST: dict[str, Any] = {
    "key": "content",
    "name": "生成正文",
    "version": "1.7.0",
    "description": "按大纲与资料正文撰写公众号正文：素材使用资料搜集保存的网页正文而不是摘要，文风只读取作者档案；整篇一次生成，前言用具体事实或问题切入，结尾收在判断或大纲给的提问上；生成后不再自动审读或修订。",
    "step": "content",
    "runnable": True,
    "requires": ["outline"],
    "models": [
        {"role": "writer", "purpose": "撰写正文与前言"},
    ],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    topic = str(getattr(project, "topic", "") or "")
    notes = str(getattr(project, "notes", "") or "")
    requirements = with_author_override(getattr(project, "requirements", None), params)
    context = build_author_context(topic, notes, requirements)

    outline = arts.get("outline") if isinstance(arts.get("outline"), dict) else None
    research = arts.get("research") if isinstance(arts.get("research"), dict) else {}
    system = content_system(outline.get("articleType") if outline else None)

    inputs = [
        input_item(
            "outline",
            "大纲",
            "上一步产物：大纲",
            outline,
            present=bool(outline and outline.get("sections")),
            required=True,
            summary=(
                f"{outline.get('title') or '未命名'} · {article_type_label(outline.get('articleType'))} · "
                f"{len(outline.get('sections') or [])} 节 · 约 {outline.get('targetWords')} 字"
                if outline
                else "尚未生成大纲"
            ),
            note="包含标题、主线、读者、章节结构与各节字数预算",
        ),
        input_item(
            "research",
            "参考素材",
            "上一步产物：资料搜集（使用保存的网页正文，不使用摘要归纳）",
            {
                "sourceCount": len(research.get("sources") or []),
                "contentCount": len(content_source_indexes(research)),
                "sources": [
                    {
                        "index": i,
                        "title": s.get("title"),
                        "site": s.get("site"),
                        "date": s.get("date") or "",
                        "url": s.get("url"),
                        "contentLength": len(str(s.get("content") or "").strip()),
                        "contentStatus": s.get("contentStatus") or "",
                    }
                    for i, s in enumerate(research.get("sources") or [])
                ],
            }
            if research
            else None,
            present=bool(research),
            required=False,
            summary=(
                f"{len(research.get('sources') or [])} 条资料 · "
                f"{len(content_source_indexes(research))} 条含正文"
                if research
                else "没有资料，只按大纲写作（不得编造数据与引语）"
            ),
            note="使用资料搜集保存的全部网页正文；大纲标注的重点素材获得更高字数配额，其余资料同样提供",
        ),
        input_item(
            "context",
            "作者要求",
            "原始选题 + 选题备注 + 写作要求 + 作者设定",
            context.strip(),
            summary=context.strip().split("\n", 1)[0] if context.strip() else "未设置作者",
            note="文风只来自作者档案；作者要求仅作创作要求，不作为事实来源",
        ),
    ]

    calls: list[dict[str, Any]] = []
    warnings: list[str] = []
    notes_out: list[str] = []

    if not outline or not outline.get("sections"):
        return build_preview(
            MANIFEST,
            inputs=inputs,
            calls=calls,
            warnings=["缺少有效大纲：请先生成或保存大纲"],
            notes=["没有大纲时不会提交任何模型请求。"],
        )

    target = int(outline.get("targetWords") or 2000)
    base_outline = {**outline, "authorContext": context, "targetWords": target}
    content_prompt, valid = build_content_prompt(base_outline, research or {})
    if not research:
        warnings.append("没有资料产物：正文不会带入参考素材，也不会出现可用的 [n] 引用编号")

    calls.append(
        model_call(
            "write",
            "整篇撰写正文",
            "writer",
            system=system,
            prompt=content_prompt,
            output_fields=[
                {"key": "intro", "label": "无标题前言", "type": "string"},
                {"key": "sections", "label": "章节正文", "type": "array"},
            ],
            note=f"目标约 {target} 字（允许上下浮动 10%），整篇一次写出前言与全部 {len(outline.get('sections') or [])} 节，保持全文连贯。",
        )
    )
    notes_out.append(f"整篇写作模式：目标 {target} 字，一次写成完整文章。")

    valid_preview = sorted(valid)
    notes_out.append(
        f"可用素材：{len(valid_preview)} 条，全部提供给正文模型（{', '.join(f'[{i}]' for i in valid_preview[:12])}{'…' if len(valid_preview) > 12 else ''}）"
        if valid_preview
        else "没有可引用的资料编号，文中不得出现具体数据或直接引语。"
    )
    notes_out.append(f"字数目标 {target}，生成后直接返回正文，不自动审读或修订。")
    notes_out.append("素材来自资料正文（sources[].content），文风只读取作者档案。")

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        params={"mode": "full", "targetWords": target},
        notes=notes_out,
    )
