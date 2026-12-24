"""选题步骤的 Skill：把选题和补充要求整理成可编辑的创作方向。"""

from __future__ import annotations

from typing import Any

from app.pipeline.research import BRIEF_FIELDS, BRIEF_SYSTEM, build_brief_prompt
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {
        "key": "genre",
        "label": "文章类型",
        "type": "string",
        "description": "默认公众号文章，如事件解读 / 观点分析 / 行业观察",
    },
    {
        "key": "theme",
        "label": "文章主题与范围",
        "type": "string",
        "description": "这篇文章真正要写的对象和边界",
    },
    {"key": "hook", "label": "切入的引子或场景", "type": "string", "description": "开头从哪里带入"},
    {
        "key": "question",
        "label": "读者真正关心的问题",
        "type": "string",
        "description": "全文要回答的核心问题",
    },
    {
        "key": "thesis",
        "label": "文章主线判断",
        "type": "string",
        "description": "贯穿全文的主线观点",
    },
    {
        "key": "counter",
        "label": "反方观点",
        "type": "string",
        "description": "需要回应或反驳的不同看法",
    },
    {"key": "audience", "label": "目标读者", "type": "string", "description": "写给谁看"},
    {"key": "avoid", "label": "避免方向", "type": "string", "description": "不要写成的样子"},
    {"key": "takeaway", "label": "读者收获", "type": "string", "description": "读完能带走什么"},
]

MANIFEST: dict[str, Any] = {
    "key": "topic",
    "name": "规划创作方向",
    "version": "1.1.0",
    "description": "读取选题、补充要求和写作要求，由模型提炼文章主题、主线判断、读者与避免方向。确认后只保存选题，不启动搜索。",
    "step": "topic",
    "runnable": False,
    "requires": [],
    "models": [{"role": "outline", "purpose": "把选题与补充要求整理成创作方向"}],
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
            "分析创作方向",
            "outline",
            system=BRIEF_SYSTEM,
            prompt=prompt,
            output_fields=OUTPUT_FIELDS,
            note="返回的字段会填入下方“创作方向”表单，可手动修改后再确认。",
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
