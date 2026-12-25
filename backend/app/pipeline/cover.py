"""第 6 步：封面生成。

先让文本模型读完正文，提炼出"画面创意"，再把创意 + 文中真实配图（素材）一起喂给图片模型。
用真实配图当参考图，封面的主体、配色会和文章内容真正对得上，而不是凭标题臆想。
"""

from __future__ import annotations

import re
import time
from typing import Any

from app.pipeline.common import js_number, noop, report
from app.providers.image import download_asset, generate_image
from app.providers.llm import complete_json

BRIEF_SYSTEM = """你是杂志美术指导。读完文章后，为它设计封面画面。
只返回 JSON：
{
  "concept": "一句话说明封面的核心视觉创意",
  "subject": "画面主体是什么（具体可画的事物，不要抽象概念）",
  "scene": "环境、构图、视角",
  "palette": "主色调描述",
  "mood": "情绪氛围",
  "negative": "画面中绝对不该出现的东西"
}
要求：
1. subject 必须是能画出来的具体物体/场景，不要"科技感""未来"这类空词。
2. 构图要为标题留出放字的空间。
3. 严禁在画面中出现任何文字、字母、数字、水印、logo。"""

STYLES: dict[str, dict[str, str]] = {
    "photo": {"label": "写实摄影", "hint": "写实新闻摄影风格，自然光，浅景深，高细节，真实质感"},
    "editorial": {
        "label": "杂志插画",
        "hint": "现代杂志编辑插画风格，几何构成，扁平高级配色，克制留白",
    },
    "tech": {"label": "科技质感", "hint": "科技产品大片风格，冷调金属与玻璃质感，精准布光，暗背景"},
    "minimal": {
        "label": "极简海报",
        "hint": "极简主义海报，大面积留白，单一主体，强对比，构图克制",
    },
}


def style_list() -> list[dict[str, Any]]:
    return [{"key": k, "label": v["label"]} for k, v in STYLES.items()]


DEFAULT_STYLE_KEY = "editorial"
DEFAULT_SIZE = "2048x1152"


def cover_settings(options: dict[str, Any] | None = None) -> dict[str, Any]:
    """把封面参数归一成实际会提交的值；封面生成与 Skill 预览共用。"""
    options = options or {}
    raw_style = options.get("style") or ""
    style = STYLES.get(raw_style) or STYLES[DEFAULT_STYLE_KEY]
    size = options.get("size") or DEFAULT_SIZE
    raw_count = js_number(options.get("count"))
    count = min(max(2 if raw_count != raw_count or raw_count == 0 else raw_count, 1), 4)
    use_materials = options.get("useMaterials") is not False
    return {
        "style": style,
        "styleKey": raw_style if raw_style in STYLES else DEFAULT_STYLE_KEY,
        "styleRequested": options.get("style") or DEFAULT_STYLE_KEY,
        "size": size,
        "count": count,
        "useMaterials": use_materials,
        "extra": str(options.get("extra") or ""),
    }


def build_cover_brief_prompt(article: dict[str, Any], settings: dict[str, Any]) -> str:
    excerpt = "\n\n".join(
        f"## {s.get('heading')}\n{strip_md(s.get('markdown'))[:400]}"
        for s in article.get("sections") or []
    )[:6000]
    subtitle_line = f"导语：{article.get('subtitle')}\n" if article.get("subtitle") else ""
    extra_line = f"\n额外要求：{settings['extra']}" if settings.get("extra") else ""
    return (
        f"标题：{article.get('title')}\n"
        f"{subtitle_line}"
        f"正文节选：\n"
        f"{excerpt}\n"
        f"\n"
        f"期望风格：{settings['style']['label']}{extra_line}"
    )


async def run_cover(
    article: dict[str, Any],
    illustrations: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
    on_progress: Any = noop,
    *,
    research: dict[str, Any] | None = None,
) -> dict[str, Any]:
    options = options or {}
    settings = cover_settings(options)
    style = settings["style"]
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
            prompt=build_cover_brief_prompt(article, settings),
        )
        data = data if isinstance(data, dict) else {}
        brief = {
            "concept": data.get("concept") or "",
            "subject": data.get("subject") or article.get("title"),
            "scene": data.get("scene") or "",
            "palette": data.get("palette") or "",
            "mood": data.get("mood") or "",
            "negative": data.get("negative") or "",
        }
    except Exception as e:  # noqa: BLE001 — 提炼失败也给出兜底创意
        brief = {
            "concept": f"围绕「{article.get('title')}」的主题视觉",
            "subject": article.get("title"),
            "scene": "居中构图，上方留出标题空间",
            "palette": "",
            "mood": "",
            "negative": "",
            "error": str(e) or type(e).__name__,
        }

    # 2) 取文中真实配图当参考素材，不足时用资料搜集阶段保存的图片补充
    materials = pick_materials(illustrations, research) if use_materials else []

    # 3) 组 prompt 出图
    prompt = build_prompt(brief=brief, style=style, has_ref=len(materials) > 0)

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
            variants.append(
                {
                    "id": f"cv{i}",
                    "imageUrl": local,
                    "remoteUrl": img["url"],
                    "size": img.get("size"),
                    "model": img.get("model"),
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
        "style": options.get("style") or "editorial",
        "size": size,
        "materials": materials,
        "variants": variants,
        "chosenId": ok[0]["id"] if ok else None,
        "error": error,
    }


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


def build_prompt(*, brief: dict[str, Any], style: dict[str, str], has_ref: bool) -> str:
    lines = [
        "设计一张横版文章封面图。",
        f"视觉创意：{brief.get('concept')}",
        f"画面主体：{brief.get('subject')}",
    ]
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
    lines.append("构图上方或一侧留出干净区域用于叠加标题文字。")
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
