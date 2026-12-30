"""第 2 步：资料 → 大纲（可编辑）。

大纲结构刻意做得扁平简单，方便前端直接编辑、增删、拖动排序。
"""

from __future__ import annotations

import math
import re
from typing import Any

from app.pipeline.article_types import (
    ARTICLE_TYPES,
    AUTO,
    DEFAULT_TYPE,
    normalize_article_type,
    outline_type_rules,
)
from app.pipeline.author import author_context
from app.pipeline.common import js_num_out, js_number, js_number_or, js_round
from app.pipeline.materials import format_hard_info, format_materials
from app.pipeline.style import NATURAL_STYLE_RULES
from app.providers.llm import complete_json

TITLE_MAX_CHARS = 64  # 公众号图文标题硬限制
SUBTITLE_MAX_CHARS = 120  # 公众号摘要硬限制


def _clip(text: str, limit: int) -> str:
    """超长截断并加省略号，保证符合公众号长度限制。"""
    if len(text) <= limit:
        return text
    return text[: limit - 1].rstrip() + "…"


SYSTEM = """你是公众号主编，先根据文章类型、原始选题、备注、读者和作者角色确定核心判断和主线。写给公众号读者的文章要围绕事情本身、来龙去脉、背后原因和读者收获展开，不是资料汇编、新闻通稿或调研报告。素材只是可取舍的原始资料，不是文章目录。除非明确要求科普，不按“定义、原理、应用、展望”铺陈。
事件解读重点讲清事情本身及其背后的原因和影响；观点评论围绕一个可讨论的判断展开，也考虑反例。不要为了制造冲突预设事实。文风只按作者设定（若有），不要另设语言风格字段。
先想清楚全文要让读者接受什么判断，再决定写哪几节、舍弃哪些资料；大纲是论证路线，不是资料主题清单。
没有标准章节顺序，结构必须按这篇的素材、核心判断和读者阅读路径来生成：可以从场景、细节或冲突切入，也可以从判断或反常识数据切入；可以按时间线、因果链、多案例对照、逐层追问、数据拆解、人物或利益相关方、反证与边界、方案推演等组织，也可以混用。不要每篇都套同一套“发生了什么—为什么—影响—怎么办/总结”结构，也不要为了齐全单设背景、原因、影响、总结之类的章节。
只返回 JSON：
{
  "articleType": "文章类型 key（hotspot / investigative / announcement / explainer / opinion）",
  "title": "文章标题（有信息量、有点击欲，但不夸张、不做标题党）",
  "titleCandidates": ["标题候选1", "标题候选2", "标题候选3"],
  "subtitle": "副标题/导语一句话",
  "endingQuestion": "结尾留给读者的一个具体问题，没有合适的问题可留空",
  "angle": "全文核心判断：一句可被论证、可被反驳的判断句（读者读完能记住什么），不要写成话题概括或资料核查计划",
  "audience": "目标读者",
  "suggestedWords": 2200,
  "sections": [
    {
      "heading": "章节标题（简洁、好读，优先判断句、数字句或具体名词短语，可带一点观点或悬念）",
      "summary": "本节要论证的分判断、推进逻辑与承接关系，不要列资料摘要",
      "points": ["支撑本节判断的关键证据、数据、案例或推理步骤（只选必要的，不罗列资料要点）", "它为什么能支撑判断、意味着什么"],
      "sourceIndexes": [0, 2],
      "imageHint": "这一节适合配什么图（具体描述画面主体，用于后续检索原图）",
      "wordBudget": 400
    }
  ]
}
要求：
1. 根据核心判断、素材和目标篇幅决定章节数和顺序，不套固定模板，不按“背景-现状-问题-建议”之类公文结构铺陈。先从上面的组织方式里选最适合这篇的一种，再给每节安排独特的推进任务（提出分判断、展开原因、对照案例、拆解数据、回应反证、落到影响等，不必每种都有，也不必按固定顺序）。简单选题可以只有一节，复杂选题充分展开。前言单独写，不列入 sections，不为凑数添加背景或总结章节。
2. sourceIndexes 标记这一节可能用到的素材编号，只是取材提示，不要求覆盖全部资料；正文整篇一次写成，会拿到全部可用资料，写作时会按核心判断取舍，这里的编号只用于配图取材、溯源和分配素材篇幅，不是写作范围，也不要为了引用而安排章节。资料缺口只供编辑内部排除不可靠内容，不要写进章节，也不要当成文章主线。热点只做引子，重点写事情本身及其影响，不逐条考证。
3. imageHint 要具体到可检索的画面主体（如"黄仁勋在 GTC 发布会舞台上手持新芯片"），不要写"相关配图"这类空话。
4. wordBudget 按论证需要分配，为前言预留少量篇幅，全文接近用户要求的总字数；不要为了凑字数保留与核心判断无关的资料。suggestedWords 是根据文章实际需要建议的总字数：结合选题复杂度、素材信息量和章节数（每节约 400–800 字，简单选题更短、复杂选题更长），不必迁就用户设置的目标字数；用户设置只是参考，供编辑决定是否采用，section 的 wordBudget 仍按用户目标字数分配。
5. 标题候选给 3–5 个，和主标题拉开差异：优先用具体数字、反差或冲突、悬念、判断句，信息量优先，不夸张、不做标题党；每个候选 15–28 字，前 12–18 字就要写清主体和冲突/信息点（手机列表里后半段常被截断）。风格要有区分：至少一个偏新闻事件、一个偏数据/清单、一个偏判断观点；不用“震惊/速看/必看/99%的人不知道”这类夸张词，感叹号和问号各最多一个。主标题和每个候选都不能超过 64 字（公众号标题硬限制）；副标题/导语不超过 120 字（公众号摘要硬限制）。
6. 小标题优先用判断句、数字句或具体名词短语；问句式小标题最多连续 1 个，不要每节都用问句。小标题要写出这篇的具体内容，不要用“背景”“原因分析”“影响”“总结”这类套在任何文章上都成立的标签。
7. endingQuestion 是一个与读者处境相关、能引发评论的具体问题（40 字以内），不要泛泛的“你怎么看”；没有合适的问题可留空。
8. 大纲要体现取舍和差异化：与核心判断无关的资料不写进文章；资料只是论据来源，不要把每条资料都安排进某一节；章节数量、顺序和小标题句式服从这篇内容，不要默认五段式、三段式或同类选题共用一套结构。
9. 标题、小标题、summary 和 points 同样要像人写的，直接写清楚具体在说什么，不要绕成抽象比喻或评论套话。
10. 标题必须和核心判断一致，不能用一个文章里并未证明的结论做标题，也不要拿片面的指标、涨幅或情绪词误导读者；主标题尽量带一个具体信息点（对象 + 关键动作/数字/判断），前 12–18 字就要写出主体和核心信息，避免抽象概括。标题候选 3–5 个，风格要有区分：至少一个偏新闻事件、一个偏判断观点、一个偏数据/清单，所有候选都要符合正文事实。
11. 硬信息覆盖检查：资料里的规格参数、价格成本、开源许可与商用限制、基准榜单成绩、生态合作方、关键时间线，是大纲必须尽量纳入的可核实信息。只要资料支持其中至少 2 类，大纲的 summary 或 points 里就要明确写出这些具体数字、条款或合作方，并分配到能承载它们的章节；资料没有的类别不要编造，也不要在章节里留「待补充」占位。
12. 文章类型决定结构、标题、开篇和篇幅：标题风格、章节数量与顺序、每节 wordBudget 都要服从所选类型的具体要求；类型要求与下面通用规则冲突时，以类型要求为准。{style_rules}"""
SYSTEM = SYSTEM.replace("{style_rules}", NATURAL_STYLE_RULES)


def system_prompt(article_type: Any = AUTO) -> str:
    """按文章类型生成大纲系统提示词：显式类型只注入该类型规则，auto 时列出全部类型。"""
    rules, _ = outline_type_rules(article_type)
    return (
        rules.strip()
        + "\n\n优先级：文章类型要求 > 通用规则；冲突时以文章类型为准。\n\n"
        + SYSTEM
    )


def build_outline_prompt(
    topic: str,
    research: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
) -> str:
    requirements = requirements or {}
    words = js_number_or(requirements.get("words"), 2000)
    research = research or {}

    requested_type = normalize_article_type(requirements.get("articleType"))
    _rules, output_type = outline_type_rules(requested_type)
    type_line = (
        f"文章类型：指定为 {ARTICLE_TYPES[requested_type]['label']}（{requested_type}），请按该类型要求规划"
        if requested_type != AUTO
        else "文章类型：自动判断（在返回 JSON 的 articleType 字段给出最合适的类型 key）"
    )
    materials = format_materials(research.get("sources"))
    prompt = (
        f"选题：{topic}\n"
        f"{type_line}\n"
        f"目标字数：约 {js_num_out(words)} 字"
        f"{f'\n选题备注：{requirements.get("notes")}' if requirements.get('notes') else ''}"
        f"{f'\n额外要求：{requirements.get("extra")}' if requirements.get('extra') else ''}"
        f"\n\n"
        f"{materials or '（暂无资料，请基于选题本身给出合理大纲）'}"
    )

    hard_info = format_hard_info((research or {}).get("digest"))
    if hard_info:
        prompt += (
            "\n\n资料包硬信息清单（大纲须覆盖其中至少 2 类可核实信息，并把具体数字/条款/合作方写进对应章节的 summary 或 points；"
            "资料没有的类别不要硬编）：\n" + hard_info
        )

    prompt += author_context(requirements)
    return prompt


_INFO_ANCHOR_RE = re.compile(r"\d+(?:\.\d+)?[%A-Za-z]?|[A-Za-z][A-Za-z0-9.+-]{2,}")


def _missing_hard_info(digest: Any, data: dict[str, Any]) -> list[str]:
    """检查大纲是否覆盖了资料包硬信息；只对带数字/专有名词的事实做校验，避免误报。"""
    if not isinstance(digest, dict):
        return []
    facts = [f for f in digest.get("hardFacts") or [] if isinstance(f, dict) and f.get("point")]
    if not facts:
        return []
    text = " ".join(
        str(v)
        for v in (
            data.get("title"),
            data.get("subtitle"),
            data.get("angle"),
            *(
                f"{s.get('heading', '')} {s.get('summary', '')} "
                + " ".join(str(p) for p in (s.get("points") or []))
                for s in (data.get("sections") or [])
                if isinstance(s, dict)
            ),
        )
    ).lower()
    checkable: list[str] = []
    missing: list[str] = []
    for fact in facts:
        point = str(fact.get("point") or "")
        anchors = [
            a.lower() for a in _INFO_ANCHOR_RE.findall(point)
            if len(a) >= 2 and not a.isdigit() or len(a) >= 3
        ]
        anchors = [a for a in anchors if a not in {"http", "https", "com"}]
        if not anchors:
            continue
        checkable.append(point)
        if not any(a in text for a in anchors):
            missing.append(point)
    if not checkable:
        return []
    covered = len(checkable) - len(missing)
    if covered >= min(2, len(checkable)):
        return []
    return missing[:10] or [f"至少覆盖 {min(2, len(checkable))} 条硬信息"]


async def run_outline(
    topic: str,
    research: dict[str, Any] | None = None,
    requirements: dict[str, Any] | None = None,
) -> dict[str, Any]:
    requirements = requirements or {}
    words = js_number_or(requirements.get("words"), 2000)
    requested_type = normalize_article_type(requirements.get("articleType"))
    system = system_prompt(requested_type)
    prompt = build_outline_prompt(topic, research, requirements)
    data, _comp = await complete_json("outline", system=system, prompt=prompt)
    if not isinstance(data, dict):
        data = {}
    wanted_type = requested_type
    if wanted_type == AUTO:
        wanted_type = normalize_article_type(data.get("articleType"))
    if wanted_type == AUTO:
        wanted_type = DEFAULT_TYPE
    data["articleType"] = wanted_type
    missing = _missing_hard_info((research or {}).get("digest"), data)
    if missing:
        retry_prompt = (
            f"{prompt}\n\n上一次大纲遗漏了资料中的关键硬信息，请重新生成完整大纲，"
            "把以下可核实事实明确写进相应章节的 summary 或 points（不得编造资料之外的数据）：\n"
            + "\n".join(f"- {point}" for point in missing)
        )
        retried, _comp = await complete_json("outline", system=system, prompt=retry_prompt)
        if isinstance(retried, dict):
            retried["articleType"] = wanted_type
            data = retried

    raw_sections = data.get("sections") or []
    total_raw = len(raw_sections)
    fallback_budget = js_round(words / max(1, total_raw or 5))

    sections: list[dict[str, Any]] = []
    for i, s in enumerate(raw_sections):
        s = s if isinstance(s, dict) else {}
        word_budget = js_number(s.get("wordBudget"))
        if math.isnan(word_budget) or word_budget == 0:
            word_budget = float(fallback_budget)
        sections.append(
            {
                "id": f"s{i + 1}",
                "heading": s.get("heading") or f"第 {i + 1} 节",
                "summary": s.get("summary") or "",
                "points": s.get("points") if isinstance(s.get("points"), list) else [],
                "sourceIndexes": (
                    s.get("sourceIndexes") if isinstance(s.get("sourceIndexes"), list) else []
                ),
                "imageHint": s.get("imageHint") or "",
                "wordBudget": js_num_out(word_budget),
            }
        )

    title = _clip(str(data.get("title") or topic), TITLE_MAX_CHARS)
    suggested = js_number(data.get("suggestedWords"))
    if not math.isfinite(suggested) or suggested <= 0:
        suggested = words
    return {
        "articleType": wanted_type,
        "title": title,
        "titleCandidates": _clean_candidates(data.get("titleCandidates"), title),
        "subtitle": _clip(str(data.get("subtitle") or ""), SUBTITLE_MAX_CHARS),
        "endingQuestion": str(data.get("endingQuestion") or "").strip(),
        "angle": data.get("angle") or "",
        "audience": data.get("audience") or "",
        "targetWords": js_num_out(words),
        "suggestedWords": js_num_out(suggested),
        "sections": sections,
    }


def _clean_candidates(value: Any, fallback_title: str) -> list[str]:
    """标题候选：去空、去重、最多 5 个、不超过公众号 64 字限制；模型没给时退回主标题。"""
    out: list[str] = []
    seen: set[str] = set()
    for raw in value if isinstance(value, list) else []:
        s = _clip(str(raw or "").strip(), TITLE_MAX_CHARS)
        if not s or s in seen:
            continue
        seen.add(s)
        out.append(s)
        if len(out) >= 5:
            break
    return out or ([_clip(fallback_title, TITLE_MAX_CHARS)] if fallback_title else [])


def _str(v: Any) -> str:
    if v is None:
        return ""
    if isinstance(v, bool):
        return "true" if v else "false"
    return str(v)


def _source_index(v: Any) -> int | float | None:
    n = js_number(v)
    if not math.isfinite(n):
        return None
    return js_num_out(n)


async def normalize_outline(outline: Any) -> dict[str, Any]:  # noqa: RUF029 — 与同步 API 解耦
    """前端编辑后回写时用，补齐缺失字段，保证下游稳定。"""
    outline = outline if isinstance(outline, dict) else {}

    raw_sections = outline.get("sections") or []
    sections: list[dict[str, Any]] = []
    for s in raw_sections:
        if not isinstance(s, dict):
            continue
        heading_raw = s.get("heading")
        if not heading_raw or not _str(heading_raw).strip():
            continue
        i = len(sections)

        if isinstance(s.get("points"), list):
            points_raw = s["points"]
        else:
            points_raw = _str(s.get("points") or "").split("\n")
        points = [p for p in (_str(x).strip() for x in points_raw) if p]

        indexes_raw = s.get("sourceIndexes") or []
        if not isinstance(indexes_raw, list):
            indexes_raw = []
        source_indexes = []
        for x in indexes_raw:
            n = _source_index(x)
            if n is not None:
                source_indexes.append(n)

        sections.append(
            {
                "id": s.get("id") or f"s{i + 1}",
                "heading": _str(heading_raw).strip(),
                "summary": _str(s.get("summary") or "").strip(),
                "points": points,
                "sourceIndexes": source_indexes,
                "imageHint": _str(s.get("imageHint") or "").strip(),
                "wordBudget": js_num_out(js_number_or(s.get("wordBudget"), 400)),
            }
        )

    if not sections:
        raise ValueError("大纲至少需要一个章节")

    target = js_number(outline.get("targetWords"))
    if math.isnan(target) or target == 0:
        target = float(sum(float(s["wordBudget"]) for s in sections))

    raw_type = normalize_article_type(outline.get("articleType"))
    if raw_type == AUTO:
        raw_type = DEFAULT_TYPE
    result: dict[str, Any] = {
        "articleType": raw_type,
        "title": _clip(_str(outline.get("title") or "").strip(), TITLE_MAX_CHARS) or "未命名文章",
        "titleCandidates": _clean_candidates(outline.get("titleCandidates"), ""),
        "subtitle": _clip(_str(outline.get("subtitle") or "").strip(), SUBTITLE_MAX_CHARS),
        "endingQuestion": _str(outline.get("endingQuestion") or "").strip(),
        "angle": _str(outline.get("angle") or "").strip(),
        "audience": _str(outline.get("audience") or "").strip(),
        "targetWords": js_num_out(target),
        "sections": sections,
    }
    suggested = js_number(outline.get("suggestedWords"))
    if math.isfinite(suggested) and suggested > 0:
        result["suggestedWords"] = js_num_out(suggested)
    return result
