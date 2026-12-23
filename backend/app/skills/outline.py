"""大纲步骤的 Skill：根据选题、写作要求和资料包规划文章结构。"""

from __future__ import annotations

from typing import Any

from app.pipeline.author import author_context
from app.pipeline.outline import SYSTEM, build_outline_prompt
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "title", "label": "文章标题", "type": "string"},
    {"key": "subtitle", "label": "副标题 / 导语", "type": "string"},
    {"key": "angle", "label": "全文主线", "type": "string"},
    {"key": "audience", "label": "目标读者", "type": "string"},
    {"key": "tone", "label": "语言风格", "type": "string"},
    {"key": "targetWords", "label": "目标字数", "type": "number"},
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
    "version": "1.1.0",
    "description": "把选题、创作方向、写作要求与资料包交给大纲模型，产出标题、主线、章节结构和每节字数预算；生成后可手动编辑。",
    "step": "outline",
    "runnable": True,
    "requires": ["research"],
    "models": [{"role": "outline", "purpose": "规划文章标题、主线与章节大纲"}],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del params
    topic = str(getattr(project, "topic", "") or "")
    notes = str(getattr(project, "notes", "") or "")
    requirements = dict(getattr(project, "requirements", None) or {})
    if notes:
        requirements["notes"] = notes
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None

    prompt = build_outline_prompt(topic, research, requirements)

    research_value: Any = None
    research_summary = "尚未搜集资料"
    if research:
        digest = research.get("digest") or {}
        sources = research.get("sources") or []
        facts = digest.get("facts") or []
        quotes = digest.get("quotes") or []
        research_value = {
            "brief": research.get("brief"),
            "digest": {
                "summary": digest.get("summary") or "",
                "facts": facts,
                "quotes": quotes,
            },
            "sources": [
                {
                    "index": i,
                    "title": s.get("title"),
                    "site": s.get("site"),
                    "date": s.get("date") or "",
                    "url": s.get("url"),
                }
                for i, s in enumerate(sources)
            ],
        }
        research_summary = (
            f"{len(sources)} 条资料 · {len(facts)} 条事实 · {len(quotes)} 条引述"
            f" · {'含已确认创作方向' if research.get('brief') else '未确认创作方向'}"
        )

    requirements_summary = f"目标约 {requirements.get('words', 2000)} 字 · 文风：{requirements.get('style') or '专业、克制、有信息密度'}"
    inputs = [
        input_item(
            "topic", "原始选题", "项目信息", topic, required=True, summary=f"{len(topic)} 字"
        ),
        input_item(
            "requirements",
            "写作要求",
            "项目设置（目标字数 / 语言风格 / 额外要求 / 作者设定）",
            {
                "words": requirements.get("words", 2000),
                "style": requirements.get("style") or "",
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
            "上一步产物：资料搜集",
            research_value,
            present=bool(research),
            required=False,
            summary=research_summary,
            note="资料包按需取舍，不是文章目录；完整素材见下方提示词",
        ),
    ]
    calls = [
        model_call(
            "outline",
            "生成大纲",
            "outline",
            system=SYSTEM,
            prompt=prompt,
            output_fields=[
                {"key": "title", "label": "文章标题", "type": "string"},
                {"key": "subtitle", "label": "副标题 / 导语", "type": "string"},
                {"key": "angle", "label": "全文主线", "type": "string"},
                {"key": "audience", "label": "目标读者", "type": "string"},
                {"key": "tone", "label": "语言风格", "type": "string"},
                {"key": "sections", "label": "章节列表", "type": "array"},
            ],
        )
    ]
    warnings: list[str] = []
    if not research:
        warnings.append("尚未搜集资料，大纲将只基于选题与写作要求生成")
    elif not research.get("brief"):
        warnings.append("资料包没有已确认的创作方向，将按原始选题与大纲要求规划")
    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        params={"words": requirements.get("words", 2000)},
        notes=["生成后的章节 id 会按 s1、s2…重新编号，字数预算会被补齐和归一化。"],
    )
