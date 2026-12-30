"""大纲步骤的 Skill：根据选题、写作要求和资料包规划文章结构。"""

from __future__ import annotations

from typing import Any

from app.pipeline.author import author_context, with_author_override
from app.pipeline.materials import content_source_indexes
from app.pipeline.article_types import article_type_label, normalize_article_type
from app.pipeline.outline import build_outline_prompt, system_prompt
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "articleType", "label": "文章类型", "type": "string"},
    {"key": "title", "label": "文章标题", "type": "string"},
    {"key": "titleCandidates", "label": "标题候选", "type": "array"},
    {"key": "subtitle", "label": "副标题 / 导语", "type": "string"},
    {"key": "endingQuestion", "label": "结尾提问", "type": "string"},
    {"key": "angle", "label": "全文主线", "type": "string"},
    {"key": "audience", "label": "目标读者", "type": "string"},
    {"key": "targetWords", "label": "目标字数", "type": "number"},
    {"key": "suggestedWords", "label": "建议字数", "type": "number"},
    {
        "key": "sections",
        "label": "章节列表",
        "type": "array",
        "description": "每节含 id、heading、summary、points、sourceIndexes、imageHint、wordBudget",
    },
]

MANIFEST: dict[str, Any] = {
    "key": "outline",
    "name": "生成大纲",
    "version": "1.5.0",
    "description": "把选题、写作要求与资料正文交给大纲模型，产出标题与标题候选、结尾提问、主线、章节结构、每节字数预算和按文章需要给出的建议字数；不读取搜集方向，文风只读取作者档案，生成后可手动编辑。",
    "step": "outline",
    "runnable": True,
    "requires": ["research"],
    "models": [{"role": "outline", "purpose": "规划文章标题、主线与章节大纲"}],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    topic = str(getattr(project, "topic", "") or "")
    notes = str(getattr(project, "notes", "") or "")
    requirements = with_author_override(getattr(project, "requirements", None), params)
    if notes:
        requirements["notes"] = notes
    requested_type = normalize_article_type(
        params.get("articleType") or requirements.get("articleType")
    )
    requirements["articleType"] = requested_type
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None

    prompt = build_outline_prompt(topic, research, requirements)
    system = system_prompt(requested_type)

    research_value: Any = None
    research_summary = "尚未搜集资料"
    if research:
        sources = research.get("sources") or []
        with_content = content_source_indexes(research)
        research_value = {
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
                for i, s in enumerate(sources)
            ],
        }
        research_summary = f"{len(sources)} 条资料 · {len(with_content)} 条含正文"

    author = requirements.get("author") or {}
    author_name = author.get("name") if isinstance(author, dict) else ""
    requirements_summary = (
        f"目标约 {requirements.get('words', 2000)} 字 · 类型：{article_type_label(requested_type)}"
        + (f" · 作者：{author_name}" if author_name else " · 未设置作者")
    )
    inputs = [
        input_item(
            "topic", "原始选题", "项目信息", topic, required=True, summary=f"{len(topic)} 字"
        ),
        input_item(
            "requirements",
            "写作要求",
            "项目设置（目标字数 / 文章类型 / 额外要求 / 作者设定）",
            {
                "words": requirements.get("words", 2000),
                "articleType": requested_type,
                "articleTypeLabel": article_type_label(requested_type),
                "extra": requirements.get("extra") or "",
                "notes": notes,
                "author": requirements.get("author"),
                "authorContext": author_context(requirements).strip(),
            },
            required=False,
            summary=requirements_summary,
        ),
        input_item(
            "research",
            "资料包",
            "上一步产物：资料搜集（使用保存的网页正文，不使用摘要归纳）",
            research_value,
            present=bool(research),
            required=False,
            summary=research_summary,
            note="资料正文按需取舍，不是文章目录；完整素材见下方提示词",
        ),
    ]
    calls = [
        model_call(
            "outline",
            "生成大纲",
            "outline",
            system=system,
            prompt=prompt,
            output_fields=[
                {"key": "articleType", "label": "文章类型", "type": "string"},
                {"key": "title", "label": "文章标题", "type": "string"},
                {"key": "titleCandidates", "label": "标题候选", "type": "array"},
                {"key": "subtitle", "label": "副标题 / 导语", "type": "string"},
                {"key": "endingQuestion", "label": "结尾提问", "type": "string"},
                {"key": "angle", "label": "全文主线", "type": "string"},
                {"key": "audience", "label": "目标读者", "type": "string"},
                {"key": "suggestedWords", "label": "建议字数", "type": "number"},
                {"key": "sections", "label": "章节列表", "type": "array"},
            ],
        )
    ]
    warnings: list[str] = []
    if not research:
        warnings.append("尚未搜集资料，大纲将只基于选题与写作要求生成")
    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        params={"words": requirements.get("words", 2000), "articleType": requested_type},
        notes=[
            "文风只来自作者档案（语言风格 / 写作习惯 / 禁止事项 / 创作偏好 / 文风样例），不再读取项目 style 或大纲 tone。",
            "生成后的章节 id 会按 s1、s2…重新编号，字数预算会被补齐和归一化。",
        ],
    )
