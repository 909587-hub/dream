"""文章类型（体裁）：在大纲阶段确定，并贯穿正文写作。

不同类型在结构、标题、开篇、篇幅和语气上要求不同，避免所有选题都写成同一种
“热点 + 背景 + 原因 + 影响 + 总结”的通用稿。这里的规则会注入大纲和正文提示词。
"""

from __future__ import annotations

from typing import Any

AUTO = "auto"
DEFAULT_TYPE = "explainer"

ARTICLE_TYPES: dict[str, dict[str, Any]] = {
    "hotspot": {
        "label": "热点快讯",
        "description": "快速响应热点：开头直接抛核心新闻点和关键数字，篇幅短、节奏快。",
        "suggestedWords": 1800,
        "outline": (
            "热点快讯：抓住事件最新进展，第一句就抛最核心的新闻事实和时间点，并带 1–2 个硬数字。"
            "标题直接写清主体 + 关键动作/数字/冲突，可有适度冲击力，但不夸张、不编造。"
            "篇幅从简（建议 1200–2200 字），章节 2–4 节，按“核心事实 → 关键细节 → 影响或争议 → 读者怎么办”组织，"
            "不铺陈泛背景、不写大段评论、不设总结章。每节 300–600 字，段落短、信息密。"
            "不要用“某月某日，某某宣布……”式的通稿开头，也不要让标题比正文情绪更重。"
        ),
        "content": (
            "本文是热点快讯：第一句直接抛最核心的新闻事实、时间点和关键数字，不要用“当地时间……宣布”"
            "“某月某日，某某宣布……”这类通稿开头，不要从背景或机构介绍起手；"
            "每节最多一个设问，禁止用反问句开启段落或小节；每节至少写出一处直接引语、现场细节或具体动作，"
            "不要只写“据报道/研究者发现”式转述；引用编号一段最多一处，不连续堆叠。"
            "主标题和全文节奏服从“快”和“准”，每段尽量控制在 2–4 句。"
            "重点写清最新进展、关键细节、对读者的直接影响和下一步怎么应对，"
            "背景只保留理解事件必需的一两句；不写冗长的原因综述，不堆砌泛论，结尾简短收束或给出具体提醒。"
        ),
    },
    "investigative": {
        "label": "调查报道",
        "description": "围绕一个问题追查证据链：时间线、数据核验、多方说法与证据边界。",
        "suggestedWords": 3500,
        "outline": (
            "调查报道：围绕一个待查清的问题组织证据链，建议 2500–4500 字、4–7 节。"
            "标题突出待查证的问题、反差或关键线索，不提前下未经证实的结论。"
            "结构按“现象/线索 → 关键时间线 → 证据与数据核验 → 各方说法 → 已证实与未解的边界”推进，"
            "每节承担一个查证任务，并明确哪些是已核实事实、哪些只是线索或推断。"
            "不得虚构采访、亲历或核查过程；资料不足时写清缺口，不用猜测补全。"
        ),
        "content": (
            "本文是调查报道：按证据链写作，每一个关键结论都要有资料支撑，并明确区分已证实事实、"
            "当事方说法与作者推断；不虚构采访、亲历或“我们调查发现”。"
            "标题与正文保持证据边界，避免把线索写成定论；对反方说法和未解问题要正面回应。"
        ),
    },
    "announcement": {
        "label": "官方公告解读",
        "description": "以官方文件、公告或政策为核心：逐条拆解关键条款、生效时间与影响对象。",
        "suggestedWords": 2200,
        "outline": (
            "官方公告解读：以官方公告/制度文件为唯一主轴，建议 1500–2800 字、3–5 节。"
            "标题准确概括公告主体与核心变化，不加情绪化形容词。"
            "结构围绕“公告说了什么（逐条关键条款、数字、时间）→ 和旧规则/旧版本对比改了什么 → "
            "谁受影响、具体怎么操作 → 什么时候生效、有哪些例外”展开，"
            "准确转述原文措辞与条款，不替官方加码，也不做无依据的推测；评价与解读须单独标出。"
        ),
        "content": (
            "本文是官方公告解读：以公告原文为依据，准确写出关键条款、数字、生效时间和适用范围，"
            "区分“公告原文说了什么”和“这意味着什么”；不做标题党，不用情绪词代替条款解读。"
            "把与普通读者直接相关的操作步骤、时间节点和例外情况写清楚，避免空泛评价。"
        ),
    },
    "explainer": {
        "label": "深度解读",
        "description": "解释来龙去脉、背后原因和影响：适合需要讲清机制与因果的选题。",
        "suggestedWords": 2800,
        "outline": (
            "深度解读：讲清事情本身、来龙去脉、背后原因和影响，建议 2000–3500 字、3–5 节。"
            "标题带一个具体信息点（对象 + 关键动作/数字/判断）。"
            "结构按因果链或逐层追问组织：现象/冲突切入 → 关键机制或原因 → 影响与反例 → 读者视角，"
            "每节只承担一个推进任务，不套固定五段式。"
        ),
        "content": (
            "本文是深度解读：讲清事情本身、来龙去脉、背后机制和影响，敢于给出明确判断，"
            "同时用一句边界或反例限制结论；避免把文章写成资料汇编或单纯新闻转述。"
        ),
    },
    "opinion": {
        "label": "观点评论",
        "description": "围绕一个可被反驳的判断展开论证：亮观点、给论据、考虑反例与边界。",
        "suggestedWords": 2200,
        "outline": (
            "观点评论：围绕一个可被论证、可被反驳的判断展开，建议 1500–3000 字、3–5 节。"
            "标题直接亮出或指向核心判断，不用没有信息量的反问。"
            "结构：提出判断 → 关键论据与案例 → 主动回应最强反例 → 限定条件与结论，"
            "论据必须来自资料中的事实、数据或案例，不靠情绪和排比推进。"
        ),
        "content": (
            "本文是观点评论：先亮出核心判断，再用事实、数据和案例论证，"
            "认真回应最强反例并说明结论成立的边界；不做居高临下的说教，不靠情绪化措辞代替论证。"
        ),
    },
}

TYPE_ORDER: list[str] = ["hotspot", "investigative", "announcement", "explainer", "opinion"]


def normalize_article_type(value: Any) -> str:
    """未知或空值统一归为 auto（由模型在生成大纲时判断）。"""
    key = str(value or "").strip().lower()
    return key if key in ARTICLE_TYPES else AUTO


def article_type_label(key: Any) -> str:
    normalized = normalize_article_type(key)
    if normalized == AUTO:
        return "自动判断"
    return str(ARTICLE_TYPES[normalized]["label"])


def article_types_api() -> list[dict[str, str]]:
    """给前端下拉框使用的类型列表（第一项为自动）。"""
    items = [{"key": AUTO, "label": "自动判断"}]
    items.extend(
        {
            "key": key,
            "label": str(ARTICLE_TYPES[key]["label"]),
            "description": str(ARTICLE_TYPES[key]["description"]),
        }
        for key in TYPE_ORDER
    )
    return items


def outline_type_rules(requested: str | None = None) -> tuple[str, str]:
    """返回（提示词规则块, 需要模型输出的类型）。

    - 显式指定类型：只注入该类型规则，并要求 articleType 输出同一个 key。
    - auto：列出所有类型与规则，让模型判断并输出最合适的具体类型。
    """
    key = normalize_article_type(requested)
    if key != AUTO:
        info = ARTICLE_TYPES[key]
        block = (
            f"\n\n本文文章类型由用户指定为「{info['label']}」（key={key}），必须按此类型规划，"
            f"JSON 中 articleType 字段输出 \"{key}\"。\n类型要求：{info['outline']}"
        )
        return block, key

    lines = ["\n\n文章类型：根据选题和素材自行判断本文类型，并在 JSON 的 articleType 字段输出对应 key，"
             "然后严格按该类型要求生成大纲。可选类型及要求："]
    for k in TYPE_ORDER:
        info = ARTICLE_TYPES[k]
        lines.append(f"- {info['label']}（{k}）：{info['outline']}")
    return "\n".join(lines), AUTO


def content_type_rules(article_type: Any) -> str:
    """正文写作的类型规则；未指定或未知时返回通用的深度解读规则。"""
    key = normalize_article_type(article_type)
    if key == AUTO:
        key = DEFAULT_TYPE
    info = ARTICLE_TYPES.get(key) or ARTICLE_TYPES[DEFAULT_TYPE]
    return f"文章类型：{info['label']}\n类型特定要求：{info['content']}"
