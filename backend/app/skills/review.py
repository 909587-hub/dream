"""正文评审（参考）步骤的 Skill：确定性规则检查 + 独立评审模型打分。"""

from __future__ import annotations

from typing import Any

from app.pipeline.author import author_context
from app.pipeline.review import JUDGE_SYSTEM, REVIEW_NOTE, build_judge_prompt
from app.skills.base import build_preview, input_item, model_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "generatedAt", "label": "评审时间", "type": "string"},
    {"key": "words", "label": "全文字数", "type": "number"},
    {"key": "model", "label": "评审模型", "type": "object"},
    {
        "key": "rules",
        "label": "规则检查",
        "type": "object",
        "description": "8 项确定性检查：套话、标题句式、收尾重复、段落长短、引用标注、跨节重复、破折号密度、章节字数偏离",
    },
    {
        "key": "judge",
        "label": "模型评审",
        "type": "object",
        "description": "overall、dimensions、strengths、issues、summary",
    },
    {"key": "judgeError", "label": "模型评审错误", "type": "string"},
    {"key": "note", "label": "说明", "type": "string"},
]

RULE_CHECKS = [
    "套话与模板过渡",
    "标题句式（冒号式 / 中文序号）",
    "收尾段句式重复",
    "段落长短变化",
    "引用标注（只查越界编号）",
    "跨节重复片段",
    "破折号密度",
    "章节字数偏离大纲",
]

MANIFEST: dict[str, Any] = {
    "key": "review",
    "name": "正文评审（参考）",
    "version": "1.1.0",
    "description": "先执行 8 项确定性规则检查，再让独立评审模型按四个维度打 1-5 分并列出问题。分数仅作参考，不作为权威结论。",
    "step": "content",
    "runnable": True,
    "requires": ["article"],
    "models": [{"role": "reviewer", "purpose": "独立评审正文并打分"}],
    "outputs": OUTPUT_FIELDS,
}


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    del params
    article = arts.get("article") if isinstance(arts.get("article"), dict) else None
    outline = arts.get("outline") if isinstance(arts.get("outline"), dict) else None
    research = arts.get("research") if isinstance(arts.get("research"), dict) else None
    requirements = getattr(project, "requirements", None) or {}

    context = author_context(requirements)
    judge_outline = {**(outline or {}), "authorContext": context} if context else outline
    sources = (research or {}).get("sources") or []

    inputs = [
        input_item(
            "article",
            "待评正文",
            "正文产物",
            {
                "title": (article or {}).get("title"),
                "words": (article or {}).get("words"),
                "markdown": (article or {}).get("markdown"),
            },
            present=bool(article and article.get("markdown")),
            required=True,
            summary=(
                f"{(article or {}).get('title') or '未命名'} · {(article or {}).get('words') or 0} 字"
                if article
                else "尚未生成正文"
            ),
        ),
        input_item(
            "outline",
            "大纲上下文",
            "大纲产物",
            outline,
            present=bool(outline),
            required=False,
            summary=(
                f"{len((outline or {}).get('sections') or [])} 节 · 标题/主线/文风会作为评审参考"
                if outline
                else "没有大纲，评审只依据正文本身"
            ),
        ),
        input_item(
            "author",
            "作者要求",
            "项目设置",
            context.strip(),
            present=bool(context.strip()),
            required=False,
            summary="会追加在评审提示词中，作为“作者要求”参考"
            if context.strip()
            else "未设置作者档案",
        ),
        input_item(
            "research",
            "资料来源范围",
            "资料搜集产物",
            None,
            present=bool(sources),
            required=False,
            summary=f"{len(sources)} 条资料，用于检查 [n] 引用编号是否越界",
        ),
    ]

    calls: list[dict[str, Any]] = []
    warnings: list[str] = []
    outputs_notes = [
        "先执行 8 项确定性规则检查（不调用模型）：" + "、".join(RULE_CHECKS) + "。",
        REVIEW_NOTE,
    ]

    if not article or not article.get("markdown"):
        return build_preview(
            MANIFEST,
            inputs=inputs,
            calls=calls,
            warnings=["缺少正文：请先生成正文"],
            notes=["没有正文时不会提交任何模型请求。"],
        )

    calls.append(
        model_call(
            "judge",
            "独立评审打分",
            "reviewer",
            system=JUDGE_SYSTEM,
            prompt=build_judge_prompt(article, judge_outline),
            output_fields=[
                {"key": "overall", "label": "总分 1-5", "type": "number"},
                {"key": "dimensions", "label": "四个维度", "type": "array"},
                {"key": "strengths", "label": "优点（最多 3 条）", "type": "string[]"},
                {"key": "issues", "label": "问题与修改建议（最多 5 条）", "type": "array"},
                {"key": "summary", "label": "总评", "type": "string"},
            ],
            note="评审模型不可用时仍返回规则检查结果，并在 judgeError 中说明原因。",
        )
    )
    if not sources:
        warnings.append("没有资料产物：引用标注检查不会标出越界编号（只统计 [n] 数量）")

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        warnings=warnings,
        notes=outputs_notes,
    )
