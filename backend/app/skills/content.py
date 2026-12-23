"""正文步骤的 Skill：3000 字以内整篇生成，长文分节起草，生成后自动审读与修订。"""

from __future__ import annotations

from typing import Any

from app.pipeline.content import (
    CHECK_SYSTEM,
    FULL_SYSTEM,
    INTRO_SYSTEM,
    build_author_context,
    build_check_prompt,
    build_content_prompt,
    build_intro_prompt,
    build_revision_prompt,
    build_section_prompt,
)
from app.pipeline.content import SYSTEM as SECTION_SYSTEM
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
    {
        "key": "editorial",
        "label": "自动审读结果",
        "type": "object",
        "description": "score、critical、issues、inRange、passed、rounds、target",
    },
]

MANIFEST: dict[str, Any] = {
    "key": "content",
    "name": "生成正文",
    "version": "1.1.0",
    "description": "按大纲与参考素材撰写公众号正文：3000 字以内整篇生成，长文逐节起草；生成后用评审模型审读，未通过时最多修订两轮。",
    "step": "content",
    "runnable": True,
    "requires": ["outline"],
    "models": [
        {"role": "writer", "purpose": "撰写正文、前言与修订稿"},
        {"role": "reviewer", "purpose": "审读全文并给出必改问题"},
    ],
    "outputs": OUTPUT_FIELDS,
}

CHECK_FIELDS = [
    {"key": "intent", "label": "意图 0-100", "type": "number"},
    {"key": "insight", "label": "深度 0-100", "type": "number"},
    {"key": "voice", "label": "自然度 0-100", "type": "number"},
    {"key": "logic", "label": "逻辑 0-100", "type": "number"},
    {"key": "facts", "label": "事实 0-100", "type": "number"},
    {"key": "role", "label": "角色一致性 0-100", "type": "number"},
    {"key": "critical", "label": "是否严重问题", "type": "boolean"},
    {"key": "issues", "label": "必改问题（最多 4 条）", "type": "string[]"},
]


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del params
    topic = str(getattr(project, "topic", "") or "")
    notes = str(getattr(project, "notes", "") or "")
    requirements = getattr(project, "requirements", None) or {}
    context = build_author_context(topic, notes, requirements)

    outline = arts.get("outline") if isinstance(arts.get("outline"), dict) else None
    research = arts.get("research") if isinstance(arts.get("research"), dict) else {}

    inputs = [
        input_item(
            "outline",
            "大纲",
            "上一步产物：大纲",
            outline,
            present=bool(outline and outline.get("sections")),
            required=True,
            summary=(
                f"{outline.get('title') or '未命名'} · {len(outline.get('sections') or [])} 节 · 约 {outline.get('targetWords')} 字"
                if outline
                else "尚未生成大纲"
            ),
            note="包含标题、主线、读者、文风、章节结构与各节字数预算",
        ),
        input_item(
            "research",
            "参考素材",
            "上一步产物：资料搜集",
            {
                "sourceCount": len(research.get("sources") or []),
                "facts": (research.get("digest") or {}).get("facts") or [],
                "brief": research.get("brief"),
            }
            if research
            else None,
            present=bool(research),
            required=False,
            summary=(
                f"{len(research.get('sources') or [])} 条资料 · "
                f"{len((research.get('digest') or {}).get('facts') or [])} 条事实"
                if research
                else "没有资料，只按大纲写作（不得编造数据与引语）"
            ),
            note="短篇按大纲引用的 sourceIndexes 选取素材；长文按节只带本节引用的素材",
        ),
        input_item(
            "context",
            "作者要求",
            "原始选题 + 选题备注 + 写作要求 + 作者设定",
            context.strip(),
            summary=context.strip().split("\n", 1)[0] if context.strip() else "未设置作者",
            note="会拼在每篇/每节提示词中，仅作创作要求，不作为事实来源",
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
    # 与 run_content 一致：无论长短篇，审读用的都是整篇素材提示词（在长文追加创作方向之前生成）
    content_prompt, valid = build_content_prompt(base_outline, research or {})
    if not research:
        warnings.append("没有资料产物：正文不会带入参考素材，也不会出现可用的 [n] 引用编号")

    if target <= 3000:
        calls.append(
            model_call(
                "write",
                "整篇撰写正文",
                "writer",
                system=FULL_SYSTEM,
                prompt=content_prompt,
                output_fields=[
                    {"key": "intro", "label": "无标题前言", "type": "string"},
                    {"key": "sections", "label": "章节正文", "type": "array"},
                ],
                note=f"目标约 {target} 字（允许上下浮动 10%），一次性写出前言与全部 {len(outline.get('sections') or [])} 节。",
            )
        )
        notes_out.append(f"整篇写作模式：目标 {target} 字（≤3000）。")
    else:
        long_outline = {
            **base_outline,
            "authorContext": context + f"\n创作方向：{(research or {}).get('brief') or ''}",
        }
        sections_spec = outline.get("sections") or []
        first_prompt = build_section_prompt(long_outline, research or {}, 0, [])
        calls.append(
            model_call(
                "write_section",
                "逐节撰写正文",
                "writer",
                system=SECTION_SYSTEM,
                prompt=first_prompt,
                output_format="Markdown",
                output_fields=[{"key": "markdown", "label": "当前章节 Markdown", "type": "string"}],
                note=(
                    f"共 {len(sections_spec)} 节，逐节调用；以下为第 1 节的提示词。"
                    "后续章节会在运行时追加“已写正文”和“上一节结尾”，并且只带入本节引用的素材。"
                ),
            )
        )
        intro_placeholder = [
            {
                "id": "s1",
                "heading": "（运行时填入已写好的各节）",
                "markdown": "（运行时填入已写好的各节正文）",
            }
        ]
        calls.append(
            model_call(
                "intro",
                "撰写前言",
                "writer",
                system=INTRO_SYSTEM,
                prompt=build_intro_prompt(long_outline, intro_placeholder),
                output_format="Markdown",
                output_fields=[{"key": "intro", "label": "前言段落", "type": "string"}],
                note="所有章节写完后调用，正文部分在运行时填入；前言字数约为正文的 1/15，限制在 40-180 字。",
            )
        )
        notes_out.append(
            f"分节写作模式：目标 {target} 字（>3000），共 {len(sections_spec)} 节，逐节生成后再写前言。"
        )

    calls.append(
        model_call(
            "check",
            "审读全文",
            "reviewer",
            system=CHECK_SYSTEM,
            prompt=build_check_prompt(content_prompt, "（运行时填入本轮生成的完整正文 Markdown）"),
            output_fields=CHECK_FIELDS,
            note=(
                "生成后自动审读，最多 3 次审读 / 2 轮修订；每轮按 90 分且无必改问题、字数在 90%-110% 内为通过。"
                "程序还会确定性检查字数与越界 [n] 引用。"
            ),
        )
    )
    calls.append(
        model_call(
            "revise",
            "按审读意见修订",
            "writer",
            system=FULL_SYSTEM,
            prompt=build_revision_prompt(
                content_prompt,
                "（运行时填入当前稿 Markdown）",
                "（运行时根据评审分数选择：针对问题局部润色 / 全文统稿 / 重写论证）",
                ["（运行时填入审读返回的必改问题）"],
            ),
            output_fields=[
                {"key": "intro", "label": "无标题前言", "type": "string"},
                {"key": "sections", "label": "章节正文", "type": "array"},
            ],
            note="仅在审读未通过时触发，最多 2 轮；保留评审排名最高的一稿。",
        )
    )

    valid_preview = sorted(valid)
    notes_out.append(
        f"素材引用范围：{len(valid_preview)} 条可引用素材（{', '.join(f'[{i}]' for i in valid_preview[:12])}{'…' if len(valid_preview) > 12 else ''}）"
        if valid_preview
        else "没有可引用的资料编号，文中不得出现具体数据或直接引语。"
    )
    notes_out.append(f"最终采用审读得分最高的一稿，字数目标 {target}。")

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        params={"mode": "full" if target <= 3000 else "sections", "targetWords": target},
        notes=notes_out,
    )
