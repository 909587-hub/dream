"""第 6 步：封面生成。

先让文本模型读完正文，提炼出"画面创意"，再把创意 + 文中真实配图（素材）一起喂给图片模型。
用真实配图当参考图，封面的主体、配色会和文章内容真正对得上，而不是凭标题臆想。
"""

from __future__ import annotations

import re
import time
from typing import Any

from app.pipeline.article_types import article_type_label
from app.pipeline.common import js_number, noop, report
from app.pipeline.cover_text import (
    FONT_FAMILIES,
    TEXT_THEMES,
    THEME_ORDER,
    apply_cover_size,
    apply_cover_text,
    font_list,
    normalize_font,
    parse_size,
    text_theme_list_api,
)
from app.providers.image import download_asset, generate_image
from app.providers.llm import complete_json

BRIEF_SYSTEM = """你是公众号封面视觉编辑。读完文章后，为它设计一张信息流封面图。
先明确：公众号封面是订阅号消息列表里“标题 + 封面图”的第一视觉入口，不是摄影作品、产品海报或抽象隐喻。读者在手机上缩略图一眼要看出：这篇文章讲的是谁、哪家公司/机构、什么工具或产品、发生了什么事件。封面可以是新闻/编辑插画、场景插画、人物+场景合成、对比拼图或数据图，不必是摄影。
只返回 JSON：
{
  "event": "文章讲的具体事件（谁/哪家公司，用了什么工具，做了什么，结果或冲突是什么；一句话）",
  "company": "涉及的公司/机构（正文明确提到的名称；没有就留空）",
  "people": "涉及的具体人物（只写正文明确出现过的姓名/身份/角色；正文没有具体人物就留空，不要编造或泛化成路人、白领、工程师等形象）",
  "tool": "涉及的工具/产品/技术/平台（正文明确提到的名称；没有就留空）",
  "concept": "封面创意：如何把上述具体人物、公司、工具和事件组织成一张信息流封面",
  "subject": "画面主体是什么（具体可画的人物、公司场景、工具/产品、事件动作的组合，不要抽象概念）",
  "scene": "环境、构图、视角",
  "palette": "主色调描述",
  "mood": "情绪氛围",
  "negative": "画面中绝对不该出现的东西",
  "evidence": "这个画面依据的文章事实（从正文中摘取的人物、地点、动作、物件或数据，一句话）",
  "style": "封面风格 key：根据文章体裁从 photo（写实摄影，适合热点快讯/现场新闻/人物新闻）、editorial（杂志插画，适合深度解读/调查报道/解释科普）、tech（科技质感，适合科技/产品/技术/公司发布/官方公告解读）、minimal（极简海报，适合观点评论/数据结论）中选最匹配文章体裁的一个",
  "needsText": false,
  "keyInfo": "需要叠加到封面上的关键信息（needsText 为 true 时给，12–24 字，优先具体数字、结论或核心事实；否则留空）"
}
要求：
1. 先从正文提取四类具体信息：company（公司/机构）、people（人物）、tool（工具/产品/技术）、event（具体事件：谁在什么场景做了什么、结果或冲突）。封面必须围绕这些文章里真实存在的信息构图：event 必填；company、people、tool 中优先用上正文能确认的两类及以上，并写进 subject/concept。正文没有具体人物时 people 留空，不要为了画面好看硬加入人物或编造路人/员工/用户形象；不要把正文里的公司、人物、工具换成无关的泛化形象。
2. 封面是文章头图，不是摄影、不是产品海报、也不是抽象隐喻。不要把画面写成“一只手拿走透明薄片/芯片/图纸”“悬浮发光线条、全息数据流、图标”“天平、锁、盾牌、拼图”这类广告式象征；除非正文明确描述了该场景。画面要让人一眼看出是本文讲的那件事，而不是任何文章都能用的通用配图。
3. 用正文里真实存在的人物、场景、工具/产品和事件动作来组织画面：正文有具体人物时，可以让人物在公司/机房/办公室/发布会/法庭等场景里操作某个工具、面对某个结果或冲突；正文没有具体人物时，就围绕公司/机构、工具/产品、数据或事件现场构图，不要硬塞人物。避免孤立的产品特写、纯背景或空泛的“科技感”画面。
4. subject 必须是能画出来的具体人物、场景、动作或物件，不要"科技感""未来"这类空词；缩到 100px 缩略图时仍能一眼看清主体和主要色块。正文有具体人物时人物优先于物件，没有人物时以具体场景/物件/数据为主体；一张封面只讲一件事。
5. 画面风格必须自洽：选择写实摄影风格时只能出现真实可拍摄的东西，不要透明发光薄片、悬浮元素、合成特效；选择插画/极简等风格时也要基于正文里的具体人物、公司和工具，不要脱离内容做纯装饰。
6. 封面默认是纯图片，不在封面上叠加文章标题：标题会显示在公众号标题栏，封面上再放一遍既重复又遮挡画面。needsText 默认 false；只有画面本身确实表达不了关键信息（如具体数字、政策条款、明确结论）时，才把 needsText 设为 true，并在 keyInfo 里给出 3–8 个关键词或一个短数字句。needsText 为 true 时，构图要在左上角留出干净、低细节的小块区域放这些短文字，主体仍放中间偏右；needsText 为 false 时主体可占满画面，构图完整有冲击力。
7. 画面只突出一个主体和一个强对比色，信息要少，避免元素堆满和低对比配色。
8. 严禁在画面中出现任何文字、字母、数字、水印、logo（需要叠加的 keyInfo 由后期单独渲染，不要让图片模型画字）。
9. keyInfo 必须是正文里的关键信息，不能是摘要/导语口吻，不要照抄或复述标题，不要用“本文/一文看懂”之类空话；控制在 3–8 个关键词或一个短数字句，和画面互补而不是重复画面。
10. concept 和 mood 要传达明确情绪或冲突感，不要平淡中性的描述。
11. 同一画面要能同时适配 2.35:1 头条封面和 1:1 转发卡片，主体不贴边、不被裁切。
12. style 必须与文章体裁对应：热点快讯、现场新闻选 photo（只能画真实可拍摄的场景和人物）；深度解读、调查报道、解释科普选 editorial；科技/产品/技术/公司发布、官方公告解读选 tech；观点评论、数据结论选 minimal。不要按个人偏好选风格。"""

JUDGE_SYSTEM = """你是公众号封面审核编辑。用户已根据正文和配图生成了封面图，现在请你看图判断：
1. 这张封面在公众号信息流里是否吸引眼球、能否增加点击：看主体是否清晰、构图和色彩对比是否有冲击力、缩到手机缩略图是否仍然醒目；
2. 它和文章标题、正文内容是否匹配，有没有误导、跑题或画面过于空泛；如果画面只是通用的广告式隐喻（如手拿走发光薄片、悬浮图标、抽象科技符号），或看不出文章里的公司/机构、工具和具体事件，matchContent 要打低分；文章本身没有具体人物时，不要因为没有人物而扣分；
3. 是否需要在这张封面上叠加文字和装饰。默认保持纯图片，不要叠加文章标题；只有当画面本身表达不了核心信息、或叠加一句简短关键信息能明显提升点击和理解时才需要文字，此时只叠加关键信息。
只返回 JSON：
{
  "attractive": 0,
  "eyeCatching": 0,
  "matchContent": 0,
  "needsText": false,
  "textTheme": "dark",
  "keyInfo": "需要文字时给 12–24 字关键信息（优先沿用提供的 keyInfo，可微调得更短更有冲击力）；不需要时留空",
  "reason": "一句话说明判断依据"
}
要求：
- attractive、eyeCatching、matchContent 各打 0–10 分。
- textTheme 只在 needsText 为 true 时从 dark（深色遮罩白字）、warm（暖棕遮罩暖黄字）、ink（浅色底深色字，适合深色画面）、fresh（青绿标签）里选一个，根据画面明暗和主色选对比度最高、最不破坏画面的；needsText 为 false 时留空。"""


def build_judge_prompt(article: dict[str, Any], brief: dict[str, Any]) -> str:
    subtitle_line = f"导语：{article.get('subtitle')}\n" if article.get("subtitle") else ""
    return (
        f"文章标题：{article.get('title') or ''}\n"
        f"{subtitle_line}"
        f"核心判断：{article.get('angle') or ''}\n"
        f"事件：{brief.get('event') or '（无）'}\n"
        f"公司：{brief.get('company') or '（无）'}\n"
        f"人物：{brief.get('people') or '（无）'}\n"
        f"工具：{brief.get('tool') or '（无）'}\n"
        f"封面创意：{brief.get('concept') or ''}\n"
        f"画面主体：{brief.get('subject') or ''}\n"
        f"正文依据：{brief.get('evidence') or '（无）'}\n"
        f"初步提炼的关键信息：{brief.get('keyInfo') or '（无）'}\n"
        "请结合这张封面图，判断它是否吸引眼球、是否与文章匹配，以及是否需要叠加文字和装饰。"
    )


async def judge_cover(
    article: dict[str, Any], brief: dict[str, Any], image_url: str
) -> dict[str, Any]:
    """看图审核封面：是否吸引点击、是否匹配内容，以及是否需要叠加文字和装饰。"""
    try:
        data, _ = await complete_json(
            "vision",
            system=JUDGE_SYSTEM,
            prompt=build_judge_prompt(article, brief),
            images=[image_url],
        )
        data = data if isinstance(data, dict) else {}
        theme = str(data.get("textTheme") or "").strip().lower()
        return {
            "attractive": js_number(data.get("attractive")),
            "eyeCatching": js_number(data.get("eyeCatching")),
            "matchContent": js_number(data.get("matchContent")),
            "needsText": data.get("needsText") is True,
            "textTheme": theme if theme in TEXT_THEMES else "",
            "keyInfo": str(data.get("keyInfo") or "").strip(),
            "reason": str(data.get("reason") or "").strip(),
        }
    except Exception as e:  # noqa: BLE001 — 审核失败时退回纯图，不中断封面生成
        return {
            "needsText": False,
            "textTheme": "",
            "keyInfo": "",
            "reason": "",
            "error": str(e) or type(e).__name__,
        }


STYLES: dict[str, dict[str, str]] = {
    "photo": {
        "label": "写实摄影",
        "hint": "写实新闻纪实摄影，真实可拍摄的场景与人物，自然光，浅景深，高细节，真实质感，不要超现实道具和合成特效",
        "genre": "热点快讯、现场感强的新闻事件、人物新闻",
    },
    "editorial": {
        "label": "杂志插画",
        "hint": "现代杂志编辑插画风格，几何构成，扁平高级配色，克制留白",
        "genre": "深度解读、调查报道、解释类科普",
    },
    "tech": {
        "label": "科技质感",
        "hint": "科技感视觉大片，冷调金属与玻璃质感，精准布光，暗背景，用场景和氛围表达主题而不是展示产品",
        "genre": "科技/产品/技术/公司发布、官方公告解读",
    },
    "minimal": {
        "label": "极简海报",
        "hint": "极简主义海报，大面积留白，单一主体，强对比，构图克制",
        "genre": "观点评论、数据或结论驱动的内容",
    },
}

# 文章体裁（大纲 articleType）到封面风格的兜底对应；首选仍由文本模型读完正文后判断。
STYLE_GENRE: dict[str, str] = {
    "hotspot": "photo",
    "investigative": "editorial",
    "announcement": "tech",
    "explainer": "editorial",
    "opinion": "minimal",
}

AUTO_STYLE_KEY = "auto"
AUTO_STYLE = {
    "label": "按文章体裁自动匹配",
    "hint": "根据文章体裁自动匹配风格（写实摄影 / 杂志插画 / 科技质感 / 极简海报）",
}


def style_for_genre(article_type: Any) -> str:
    return STYLE_GENRE.get(str(article_type or ""), DEFAULT_STYLE_KEY)


def style_list() -> list[dict[str, Any]]:
    return [{"key": k, "label": v["label"]} for k, v in STYLES.items()]


DEFAULT_STYLE_KEY = "editorial"
DEFAULT_SIZE = "1880x800"  # 公众号主封面 2.35:1（约 900x383），取 2 倍出图更清晰

# 风格与开源字体的默认搭配；用户也可以直接指定 font。
STYLE_FONT: dict[str, str] = {
    "photo": "sans",
    "editorial": "serif",
    "tech": "smiley",
    "minimal": "xiaowei",
}

# 封面文字策略：auto 默认纯图，只有画面表达不了关键信息时才叠加 keyInfo；
# 也可以强制纯图、只叠关键信息或叠加标题+关键信息。
TEXT_MODES = ("auto", "none", "keyInfo", "title")


def font_list_api() -> list[dict[str, Any]]:
    """供设置页/前端展示的字体选项（含 auto）。"""
    return [
        {"key": "auto", "label": "自动匹配风格"},
        *font_list(),
    ]


def text_theme_list() -> list[dict[str, Any]]:
    """供前端展示的封面文字配色/装饰主题选项（含 auto）。"""
    return text_theme_list_api()


def cover_settings(options: dict[str, Any] | None = None) -> dict[str, Any]:
    """把封面参数归一成实际会提交的值；封面生成与 Skill 预览共用。"""
    options = options or {}
    raw_style = str(options.get("style") or "").strip()
    if raw_style in STYLES:
        style_key = raw_style
        style = STYLES[style_key]
    elif raw_style in ("", AUTO_STYLE_KEY):
        style_key = AUTO_STYLE_KEY
        style = AUTO_STYLE
    else:
        style_key = DEFAULT_STYLE_KEY
        style = STYLES[DEFAULT_STYLE_KEY]
    size = options.get("size") or DEFAULT_SIZE
    raw_count = js_number(options.get("count"))
    count = min(max(2 if raw_count != raw_count or raw_count == 0 else raw_count, 1), 4)
    use_materials = options.get("useMaterials") is not False
    raw_font = str(options.get("font") or "").strip()
    if raw_font in FONT_FAMILIES:
        font_key = raw_font
    else:
        font_key = STYLE_FONT.get(style_key, "sans") if style_key in STYLE_FONT else "auto"
    raw_theme = str(options.get("textTheme") or "").strip().lower()
    text_theme = raw_theme if raw_theme in TEXT_THEMES else "auto"
    raw_text_mode = str(options.get("textMode") or "").strip()
    text_mode = raw_text_mode if raw_text_mode in TEXT_MODES else "auto"
    return {
        "style": style,
        "styleKey": style_key,
        "styleRequested": style_key,
        "fontKey": font_key,
        "font": normalize_font(font_key),
        "fontRequested": raw_font or "auto",
        "textTheme": text_theme,
        "textMode": text_mode,
        "size": size,
        "count": count,
        "useMaterials": use_materials,
        "extra": str(options.get("extra") or ""),
    }


def build_cover_brief_prompt(
    article: dict[str, Any], settings: dict[str, Any], article_type: str = ""
) -> str:
    excerpt = "\n\n".join(
        f"## {s.get('heading')}\n{strip_md(s.get('markdown'))[:400]}"
        for s in article.get("sections") or []
    )[:6000]
    subtitle_line = f"导语：{article.get('subtitle')}\n" if article.get("subtitle") else ""
    extra_line = f"额外要求：{settings['extra']}\n" if settings.get("extra") else ""
    genre_line = f"文章体裁：{article_type_label(article_type)}\n" if article_type else ""
    if settings.get("styleKey") == AUTO_STYLE_KEY:
        style_options = "；".join(
            f"{k}（{v['label']}，适合{v['genre']}）" for k, v in STYLES.items()
        )
        style_line = f"封面风格：根据文章体裁自动选择，在 JSON 的 style 字段输出最匹配的 key（{style_options}）\n"
    else:
        style_line = f"期望风格：{settings['style']['label']}\n"
    return (
        f"标题：{article.get('title')}\n"
        f"{subtitle_line}"
        f"{genre_line}"
        f"正文节选：\n"
        f"{excerpt}\n"
        f"\n"
        f"{style_line}"
        f"{extra_line}"
        f"请围绕文章里的公司、人物、工具和具体事件构思封面画面，不要把它做成产品展示、广告海报或抽象隐喻。"
    )


async def run_cover(
    article: dict[str, Any],
    illustrations: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    on_progress: Any = noop,
    *,
    research: dict[str, Any] | None = None,
    article_type: str = "",
) -> dict[str, Any]:
    options = options or {}
    settings = cover_settings(options)
    size = settings["size"]
    count = settings["count"]
    use_materials = settings["useMaterials"]

    await report(on_progress, {"stage": "brief", "message": "正在读正文、提炼封面创意…"})

    # 1) 读正文，提炼画面创意
    brief: dict[str, Any]
    try:
        data, _comp = await complete_json(
            "outline",
            system=BRIEF_SYSTEM,
            prompt=build_cover_brief_prompt(article, settings, article_type),
        )
        data = data if isinstance(data, dict) else {}
        brief_style = str(data.get("style") or "").strip()
        brief = {
            "event": str(data.get("event") or "").strip(),
            "company": str(data.get("company") or "").strip(),
            "people": str(data.get("people") or "").strip(),
            "tool": str(data.get("tool") or "").strip(),
            "concept": data.get("concept") or "",
            "subject": data.get("subject") or article.get("title"),
            "scene": data.get("scene") or "",
            "palette": data.get("palette") or "",
            "mood": data.get("mood") or "",
            "negative": data.get("negative") or "",
            "evidence": str(data.get("evidence") or "").strip(),
            "needsText": data.get("needsText") is True,
            "keyInfo": str(data.get("keyInfo") or "").strip(),
        }
    except Exception as e:  # noqa: BLE001 — 提炼失败也给出兜底创意
        brief_style = ""
        brief = {
            "event": "",
            "company": "",
            "people": "",
            "tool": "",
            "concept": f"围绕「{article.get('title')}」的主题视觉",
            "subject": article.get("title"),
            "scene": "居中构图，主体饱满",
            "palette": "",
            "mood": "",
            "negative": "",
            "evidence": "",
            "needsText": False,
            "keyInfo": "",
            "error": str(e) or type(e).__name__,
        }

    # 风格默认跟文章体裁走：文本模型读完正文后给出 style，失败时按大纲体裁兜底
    if settings["styleKey"] in STYLES:
        style_key = settings["styleKey"]
    elif brief_style in STYLES:
        style_key = brief_style
    else:
        style_key = style_for_genre(article_type)
    style = STYLES[style_key]
    if settings["fontRequested"] == "auto":
        font_key = STYLE_FONT.get(style_key, "sans")
        font = normalize_font(font_key)
    else:
        font = settings["font"]

    # 2) 取文中真实配图当参考素材，不足时用资料搜集阶段保存的图片补充
    materials = pick_materials(illustrations, research) if use_materials else []

    # 3) 组 prompt 出图：先生成纯图，之后由视觉模型看图判断是否需要叠字
    target = parse_size(size)
    square = bool(target and target[0] == target[1])
    prompt = build_prompt(
        brief=brief,
        style=style,
        has_ref=len(materials) > 0,
        square=square,
        needs_text=False,
    )

    variants: list[dict[str, Any]] = []
    i = 0
    while i < count:
        try:
            img = await generate_image(
                prompt=prompt if i == 0 else f"{prompt}\n换一个不同的构图与视角。",
                size=size,
                ref_images=materials,
            )
            ts = int(time.time() * 1000)
            try:
                local = await download_asset(img["url"], f"cover-{ts}-{i}")
            except Exception:  # noqa: BLE001 — 落盘失败退回远程地址
                local = img["url"]
            # 先归一成公众号封面的准确比例，再审核/叠字，避免模型忽略尺寸导致裁切
            final_size = apply_cover_size(local, size)
            judge: dict[str, Any] | None = None
            overlay_title = overlay_highlight = ""
            # 1:1 转发卡片不放文字；横版先让视觉模型看图判断是否吸引、是否匹配、是否需要文字
            if not square:
                judge = await judge_cover(article, brief, img["url"])
                overlay_title, overlay_highlight = _overlay_text(
                    settings, brief, article, judge
                )
            if not square and (overlay_title or overlay_highlight):
                text_theme = settings["textTheme"]
                if text_theme == "auto":
                    text_theme = str(judge.get("textTheme") or "") if judge else ""
                if text_theme not in TEXT_THEMES:
                    text_theme = THEME_ORDER[i % len(THEME_ORDER)]
                apply_cover_text(
                    local,
                    title=overlay_title,
                    highlight=overlay_highlight,
                    font=font,
                    theme=text_theme,
                )
            variants.append(
                {
                    "id": f"cv{i}",
                    "imageUrl": local,
                    "remoteUrl": img["url"],
                    "size": f"{final_size[0]}x{final_size[1]}" if final_size else img.get("size"),
                    "model": img.get("model"),
                    "judge": judge,
                    "overlay": {"title": overlay_title, "highlight": overlay_highlight},
                }
            )
        except Exception as e:  # noqa: BLE001 — 单张失败不影响其他变体
            variants.append({"id": f"cv{i}", "error": str(e) or type(e).__name__})
        i += 1

    ok = [v for v in variants if v.get("imageUrl")]
    error = ""
    if not ok:
        error = next((v["error"] for v in variants if v.get("error")), None) or "封面生成失败"

    return {
        "brief": brief,
        "prompt": prompt,
        "style": style_key,
        "font": settings["fontRequested"],
        "textTheme": settings["textTheme"],
        "textMode": settings["textMode"],
        "size": size,
        "materials": materials,
        "variants": variants,
        "chosenId": ok[0]["id"] if ok else None,
        "error": error,
    }


def _overlay_text(
    settings: dict[str, Any],
    brief: dict[str, Any],
    article: dict[str, Any],
    judge: dict[str, Any] | None = None,
) -> tuple[str, str]:
    """按文字策略和视觉审核结果决定封面要叠加什么：默认纯图，需要时只叠关键信息，不叠标题。"""
    mode = settings.get("textMode") or "auto"
    key_info = str((judge or {}).get("keyInfo") or brief.get("keyInfo") or "").strip()
    title = str(article.get("title") or "").strip()
    if mode == "none":
        return "", ""
    if mode == "title":
        return title, key_info
    if mode == "keyInfo":
        return "", key_info
    # auto：以视觉模型看图判断为准；没有审核结果时退回文本创意的 needsText
    needs = judge.get("needsText") if judge else brief.get("needsText")
    if needs and key_info:
        return "", key_info
    return "", ""


def _reference_url(item: dict[str, Any]) -> str:
    """封面参考图需要外部模型可访问的公网地址，优先取原始远程 URL。"""
    for key in ("remoteUrl", "imageUrl"):
        url = item.get(key)
        if isinstance(url, str) and re.match(r"^https?:", url):
            return url
    return ""


def pick_materials(
    illustrations: dict[str, Any] | None, research: dict[str, Any] | None = None
) -> list[str]:
    """优先用文中真实原图当参考；不足 3 张时用资料阶段收集的图片补齐。"""
    out: list[str] = []
    for s in (illustrations or {}).get("sections") or []:
        chosen_id = s.get("chosenId")
        c = next((x for x in (s.get("candidates") or []) if x.get("id") == chosen_id), None)
        if c and c.get("kind") == "original":
            url = _reference_url(c)
            if url and url not in out:
                out.append(url)
    for im in (research or {}).get("images") or []:
        if len(out) >= 3:
            break
        if not isinstance(im, dict):
            continue
        url = _reference_url(im)
        if url and url not in out:
            out.append(url)
    return out[:3]


def build_prompt(
    *,
    brief: dict[str, Any],
    style: dict[str, str],
    has_ref: bool,
    square: bool = False,
    needs_text: bool = False,
) -> str:
    lines = [
        "设计一张方形（1:1）文章封面图。" if square else "设计一张横版文章封面图。",
        f"视觉创意：{brief.get('concept')}",
        f"画面主体：{brief.get('subject')}",
    ]
    if brief.get("event"):
        lines.append(f"文章事件：{brief['event']}")
    if brief.get("company"):
        lines.append(f"涉及公司/机构：{brief['company']}")
    if brief.get("people"):
        lines.append(f"涉及人物：{brief['people']}")
    if brief.get("tool"):
        lines.append(f"涉及工具/产品：{brief['tool']}")
    if brief.get("scene"):
        lines.append(f"构图与环境：{brief['scene']}")
    if brief.get("palette"):
        lines.append(f"色调：{brief['palette']}")
    if brief.get("mood"):
        lines.append(f"氛围：{brief['mood']}")
    lines.append(f"风格：{style['hint']}")
    if has_ref:
        lines.append(
            "参考图提供的是文章中的真实画面素材，请沿用其中的主体特征与色彩气质，"
            "但重新构图，不要直接拼贴或复制参考图。"
        )
    if square:
        lines.append("主体居中、构图饱满，画面不叠加标题文字。")
    elif needs_text:
        lines.append(
            "主体放在画面右侧，左上角留出一小块干净、低细节的区域，"
            "供后期叠加少量关键信息文字；画面主体仍要完整、有冲击力。"
        )
    else:
        lines.append(
            "封面以纯画面表达内容，不叠加标题或文字；主体可以占据画面主要区域，"
            "构图完整、有视觉冲击力，不要在左侧刻意留空。"
        )
    lines.append(
        "画面要基于文章中的具体公司/机构、人物（正文有则用，没有不硬加）、工具和事件，不要加入与正文无关的象征物、悬浮发光元素或广告式道具。"
    )
    lines.append(
        "严格禁止：画面中出现任何文字、字幕、字母、数字、logo、水印、二维码、边框"
        f"{f'；{brief.get("negative")}' if brief.get('negative') else ''}。"
    )
    return "\n".join(lines)


def strip_md(md: Any) -> str:
    s = str(md or "")
    s = re.sub(r"^#{1,6}\s+", "", s, flags=re.MULTILINE)
    s = re.sub(r"!\[[^\]]*\]\([^)]*\)", "", s)
    s = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", s)
    s = re.sub(r"[*`>]", "", s)
    s = re.sub(r"\s+", " ", s)
    return s.strip()
