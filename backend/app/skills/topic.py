"""选题步骤的 Skill：把选题和补充要求整理成只用于资料搜集的搜集方向。"""

from __future__ import annotations

from typing import Any

from app.pipeline.research import BRIEF_FIELDS, BRIEF_SYSTEM, build_brief_prompt
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {
        "key": "theme",
        "label": "搜集主题与范围",
        "type": "string",
        "description": "这次资料搜集要查清的主题和边界",
    },
    {
        "key": "question",
        "label": "想弄清的核心问题",
        "type": "string",
        "description": "资料要回答的核心问题",
    },
    {
        "key": "avoid",
        "label": "搜集避开的方向",
        "type": "string",
        "description": "搜集资料时不要偏向的内容",
    },
]

MANIFEST: dict[str, Any] = {
    "key": "topic",
    "name": "规划搜集方向",
    "version": "1.2.0",
    "description": "读取选题和补充要求，由模型提炼资料搜集的主题、核心问题与避开方向。只作用于资料搜集，不预设文章结构、论点或写法。确认后只保存选题，不启动搜索。",
    "step": "topic",
    "runnable": False,
    "requires": [],
    "models": [{"role": "outline", "purpose": "把选题与补充要求整理成资料搜集方向"}],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del arts
    topic = str(params.get("topic") or getattr(project, "topic", "") or "").strip()
    raw_notes = params.get("notes")
    if raw_notes is None:
        raw_notes = getattr(project, "notes", "") or ""
    requirements = getattr(project, "requirements", None) or {}
    extra = str(requirements.get("extra") or "")
    notes = "\n".join(filter(None, [str(raw_notes).strip(), extra]))
    prompt, scope = build_brief_prompt(topic, notes)

    inputs = [
        input_item("topic", "原始选题", "项目信息", topic, required=True),
        input_item(
            "notes",
            "补充要求",
            "项目信息 + 写作要求",
            notes,
            required=False,
            summary=f"{len(notes)} 字" if notes else "未填写",
            note="来源：选题备注 + 项目写作要求（extra）",
        ),
    ]
    calls = [
        model_call(
            "brief",
            "分析搜集方向",
            "outline",
            system=BRIEF_SYSTEM,
            prompt=prompt,
            output_fields=OUTPUT_FIELDS,
            note="返回的字段会填入下方“搜集方向”表单，可手动修改后再确认；只作用于资料搜集。",
        )
    ]
    warnings: list[str] = []
    if scope:
        warnings.append(f"检测到行业分析范围：{scope}（标题只作引子，会要求围绕该行业整体展开）")
    elif not topic:
        warnings.append("请先填写选题")
    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        params={"topic": topic, "notes": str(raw_notes).strip()},
        warnings=warnings,
        notes=[f"输出字段：{' / '.join(BRIEF_FIELDS)}"],
    )
