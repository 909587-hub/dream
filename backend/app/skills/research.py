"""资料搜集步骤的 Skill：规划检索方向 → 多路搜索 → 归纳素材包。"""

from __future__ import annotations

from typing import Any

from app.pipeline.author import author_context, with_author_override
from app.pipeline.research import (
    BRIEF_FIELDS,
    DIGEST_SYSTEM,
    build_angle_prompt,
    build_digest_prompt,
)
from app.skills.base import build_preview, input_item, model_call, search_call

OUTPUT_FIELDS: list[dict[str, str]] = [
    {"key": "brief", "label": "搜集方向", "type": "object", "description": "确认或生成的资料搜集方向"},
    {
        "key": "angles",
        "label": "检索角度",
        "type": "string[]",
        "description": "实际执行的 4-6 组检索词",
    },
    {
        "key": "sources",
        "label": "资料来源",
        "type": "object[]",
        "description": "去重后的网页：标题、链接、站点、日期、摘要、所属角度，以及整页正文与抓取状态",
    },
    {
        "key": "imageQueries",
        "label": "配图检索词",
        "type": "string[]",
        "description": "独立图片搜集实际使用的画面检索词，与文字检索角度分开规划",
    },
    {
        "key": "images",
        "label": "图片素材",
        "type": "object[]",
        "description": "独立图片搜索结果与资料网页配图合并、校验并保存到本地 assets 的配图（含远程原图地址），供配图与封面复用",
    },
    {
        "key": "digest.summary",
        "label": "资料概述",
        "type": "string",
        "description": "300 字以内的选题全景",
    },
    {
        "key": "digest.angles",
        "label": "建议切入角度",
        "type": "string[]",
        "description": "供大纲参考的角度",
    },
    {
        "key": "digest.facts",
        "label": "关键事实",
        "type": "object[]",
        "description": "事件/细节/案例/数据/背景/观点/反证，带 sourceIndex",
    },
    {
        "key": "digest.quotes",
        "label": "可用引述",
        "type": "object[]",
        "description": "原话、说话人、sourceIndex",
    },
    {
        "key": "digest.gaps",
        "label": "资料缺口",
        "type": "string[]",
        "description": "仅编辑内部参考，不写进正文",
    },
    {
        "key": "degraded",
        "label": "是否降级",
        "type": "boolean",
        "description": "搜索链路降级或失败时为 true",
    },
]

MANIFEST: dict[str, Any] = {
    "key": "research",
    "name": "搜集资料",
    "version": "1.4.0",
    "description": "先让模型把选题拆成 4-6 个互补检索词和 2-3 个画面检索词，文字与图片分开搜集：文字检索并发搜索并按 URL/标题去重、抓取整页正文；图片检索独立走图片搜索，直接取原图地址（只返回网页时回退抓页取图），同时下载校验资料网页配图到本地素材库，最后把检索结果归纳成结构化素材包（事实、引述、缺口）。",
    "step": "research",
    "runnable": True,
    "requires": ["topic"],
    "models": [
        {"role": "outline", "purpose": "规划检索词、归纳资料素材包"},
    ],
    "outputs": OUTPUT_FIELDS,
}

SOURCE_PLACEHOLDER = (
    "（运行时插入：各检索词返回的网页，按 URL 与标题去重后编号 [0][1]…，含标题、站点/日期、"
    "链接、摘要与整页正文节选；正文抓取成功后才进入本步归纳）"
)


def _confirmed_brief(params: dict[str, Any]) -> Any:
    # 与 handle_research 一致：只有本次任务参数显式带了 brief 才算已确认方向
    raw = params.get("brief")
    if isinstance(raw, dict) and str(raw.get("theme") or "").strip():
        return {key: str(raw.get(key) or "") for key in BRIEF_FIELDS}
    return None


def preview(project: Any, arts: dict[str, Any], params: dict[str, Any]) -> dict[str, Any]:
    topic = str(getattr(project, "topic", "") or "")
    notes = str(getattr(project, "notes", "") or "")
    requirements = with_author_override(getattr(project, "requirements", None), params)
    extra = str(requirements.get("extra") or "")
    author_block = author_context(requirements).strip()
    combined_notes = "\n".join(filter(None, [notes, extra])) + author_context(requirements)

    raw_brief = params.get("brief") if "brief" in params else None
    confirmed = _confirmed_brief(params)

    angle_system, angle_prompt = build_angle_prompt(topic, combined_notes, confirmed)
    search = search_call(
        "按检索词搜索",
        "（由上一步返回的检索词决定，最多 6 组，并行执行）",
        limit=8,
        intent="research",
        note="按 URL 与标题去重并保留首次出现顺序；单个检索词失败不影响其他角度。",
    )
    image_search = search_call(
        "按画面检索词搜集配图",
        "（由上一步返回的 2-3 个 imageAngles 画面检索词决定，并行执行）",
        limit=10,
        intent="image",
        key="image_search",
        note="与文字检索分开：图片搜索直接返回原图地址时直接下载校验；只返回网页地址时回退抓取结果页配图；未规划画面词时按选题兜底。",
    )

    scope = (confirmed or {}).get("theme") or topic
    brief_for_digest = confirmed or {key: "…" for key in BRIEF_FIELDS}
    digest_prompt = build_digest_prompt(
        scope,
        combined_notes,
        SOURCE_PLACEHOLDER,
        confirmed=bool(confirmed),
        brief=brief_for_digest,
    )

    inputs = [
        input_item(
            "topic", "原始选题", "项目信息", topic, required=True, summary=f"{len(topic)} 字"
        ),
        input_item(
            "notes",
            "补充要求",
            "选题备注 + 写作要求 + 作者设定",
            "\n".join(
                part
                for part in (
                    f"【选题备注】{notes}" if notes else "",
                    f"【写作要求】{extra}" if extra else "",
                    f"【作者设定】{author_block}" if author_block else "",
                )
                if part
            )
            or combined_notes,
            required=False,
            summary=f"{len(combined_notes)} 字" if combined_notes else "未填写",
            note="选题备注、写作要求(extra)和作者设定会合并后随提示词提交",
        ),
        input_item(
            "brief",
            "已确认的搜集方向",
            "选题步骤确认 / 本次任务参数",
            confirmed,
            present=bool(confirmed),
            required=False,
            summary="已确认，模型不得改写方向" if confirmed else "未确认（由模型在本步规划）",
        ),
    ]

    calls = [
        model_call(
            "angles",
            "规划检索方向",
            "outline",
            system=angle_system,
            prompt=angle_prompt,
            output_fields=[
                {"key": "angles", "label": "检索词", "type": "string[]"},
                {"key": "imageAngles", "label": "配图检索词", "type": "string[]"},
                *([] if confirmed else [{"key": "brief", "label": "搜集方向", "type": "object"}]),
            ],
            note="已确认方向时只返回检索词；否则同时返回搜集方向。imageAngles 直接描述画面主体，供独立图片搜集使用；缺失时按选题兜底。",
        ),
        search,
        image_search,
        model_call(
            "digest",
            "归纳素材包",
            "outline",
            system=DIGEST_SYSTEM,
            prompt=digest_prompt,
            output_fields=[
                {"key": "summary", "label": "选题全景概述", "type": "string"},
                {"key": "angles", "label": "建议切入角度", "type": "string[]"},
                {"key": "facts", "label": "关键事实", "type": "object[]"},
                {"key": "quotes", "label": "可用引述", "type": "object[]"},
                {"key": "gaps", "label": "资料缺口", "type": "string[]"},
            ],
            note="运行时会把真实检索结果填入“检索结果”部分；结果为 0 条时直接返回降级结果，不调用本步。",
        ),
    ]

    warnings: list[str] = []
    if "brief" in params and isinstance(raw_brief, dict) and not confirmed:
        warnings.append("搜集方向缺少主题（theme），本次会按未确认处理")
    if not search["chain"]:
        warnings.append("未配置搜索链路（config/models.json 的 search.chain）")
    if not topic.strip():
        warnings.append("请先填写选题")

    return build_preview(
        MANIFEST,
        inputs=inputs,
        calls=calls,
        params={"brief": confirmed} if confirmed else {},
        warnings=warnings,
        notes=[
            "检索角度由“规划检索方向”返回后才会确定；素材包提示词中的搜集方向与检索结果均为运行时填入。",
            "去重后会抓取每篇资料网页的整页正文（最多 5 万字），存入 sources[].content，并记录抓取状态。",
            "同时会独立执行图片检索（intent=image），与资料网页配图轮流合并去重后保存到 data/assets 本地素材库并写入 images，供配图与封面步骤复用。",
            "若所有检索词都没有结果，会直接返回 degraded 状态和说明，不调用归纳模型。",
        ],
    )
