"""封面文字叠加：把文章标题与正文关键信息渲染到图片模型生成的封面图上。

图片模型画中文文字容易乱码，所以生成时仍要求画面留白、不出现文字，
下载后再用 Pillow 把标题和关键信息叠加上去，保证文字准确、排版可控。
封面不放摘要/副标题，而是展示从正文提炼的关键信息（数字、结论、核心事实）。
"""

from __future__ import annotations

import logging
import os
import re
from functools import lru_cache
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageOps

from app.settings import get_settings

logger = logging.getLogger(__name__)

FONT_DIR = Path(__file__).with_name("fonts")

# 开源字体（OFL / 文鼎公共许可 / Apache）按族分组：标题用粗体，关键信息用常规体。
# 所有字体均可免费商用；.ttc 需要选对简体中文字面（index），见 _face_index。
FONT_FAMILIES: dict[str, dict[str, object]] = {
    "sans": {
        "label": "黑体 · 思源黑体",
        "files": {
            "bold": [
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/STHeiti Medium.ttc",
            ],
            "regular": [
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-microhei.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                "/usr/share/fonts/wqy-zenhei/wqy-zenhei.ttc",
                "/System/Library/Fonts/PingFang.ttc",
                "/System/Library/Fonts/STHeiti Light.ttc",
            ],
        },
    },
    "serif": {
        "label": "宋体 · 思源宋体",
        "files": {
            "bold": [
                "/usr/share/fonts/opentype/noto/NotoSerifCJK-Bold.ttc",
                "/usr/share/fonts/truetype/noto/NotoSerifCJK-Bold.ttc",
                "/usr/share/fonts/truetype/arphic/uming.ttc",
                "/System/Library/Fonts/Songti.ttc",
            ],
            "regular": [
                "/usr/share/fonts/opentype/noto/NotoSerifCJK-Regular.ttc",
                "/usr/share/fonts/truetype/noto/NotoSerifCJK-Regular.ttc",
                "/usr/share/fonts/truetype/arphic/uming.ttc",
                "/System/Library/Fonts/Songti.ttc",
            ],
        },
    },
    "kai": {
        "label": "楷体 · 文鼎楷体",
        "files": {
            "bold": [
                "/usr/share/fonts/truetype/arphic/ukai.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                "/System/Library/Fonts/Kaiti.ttc",
            ],
            "regular": [
                "/usr/share/fonts/truetype/arphic/ukai.ttc",
                "/usr/share/fonts/truetype/wqy/wqy-zenhei.ttc",
                "/System/Library/Fonts/Kaiti.ttc",
            ],
        },
    },
    "brush": {
        "label": "毛笔 · 马善政楷书",
        "files": {
            "bold": [str(FONT_DIR / "MaShanZheng-Regular.ttf")],
            "regular": [str(FONT_DIR / "MaShanZheng-Regular.ttf")],
        },
    },
    "xiaowei": {
        "label": "展示宋 · ZCOOL 小薇",
        "files": {
            "bold": [str(FONT_DIR / "ZCOOLXiaoWei-Regular.ttf")],
            "regular": [str(FONT_DIR / "ZCOOLXiaoWei-Regular.ttf")],
        },
    },
    "smiley": {
        "label": "潮酷黑 · 得意黑",
        "files": {
            "bold": [str(FONT_DIR / "SmileySans-Oblique.ttf")],
            "regular": [str(FONT_DIR / "SmileySans-Oblique.ttf")],
        },
    },
    "huangyou": {
        "label": "粗标题 · 站酷庆科黄油体",
        "files": {
            "bold": [str(FONT_DIR / "ZCOOLQingKeHuangYou-Regular.ttf")],
            "regular": [str(FONT_DIR / "ZCOOLQingKeHuangYou-Regular.ttf")],
        },
    },
    "kuaile": {
        "label": "活泼圆体 · 站酷快乐体",
        "files": {
            "bold": [str(FONT_DIR / "ZCOOLKuaiLe-Regular.ttf")],
            "regular": [str(FONT_DIR / "ZCOOLKuaiLe-Regular.ttf")],
        },
    },
    "longcang": {
        "label": "手写行书 · 龙藏体",
        "files": {
            "bold": [str(FONT_DIR / "LongCang-Regular.ttf")],
            "regular": [str(FONT_DIR / "LongCang-Regular.ttf")],
        },
    },
}
# 封面文字配色与装饰主题：不同变体自动轮换，避免每张封面都是白字黑遮罩。
TEXT_THEMES: dict[str, dict[str, object]] = {
    "dark": {
        "label": "深色渐变",
        "scrim": (24, 24, 24),
        "scrimAlpha": 150,
        "title": (255, 255, 255),
        "highlight": (236, 238, 242),
        "accent": (255, 196, 0),
        "layout": "bar-left",
        "shadow": (0, 0, 0),
    },
    "warm": {
        "label": "暖色强调",
        "scrim": (38, 22, 12),
        "scrimAlpha": 158,
        "title": (255, 255, 255),
        "highlight": (255, 214, 120),
        "accent": (255, 138, 61),
        "layout": "top-rule",
        "shadow": (0, 0, 0),
    },
    "ink": {
        "label": "浅色墨字",
        "scrim": (246, 244, 238),
        "scrimAlpha": 208,
        "title": (24, 24, 28),
        "highlight": (70, 70, 78),
        "accent": (198, 40, 40),
        "layout": "corner",
        "shadow": None,
    },
    "fresh": {
        "label": "青绿标签",
        "scrim": (12, 30, 36),
        "scrimAlpha": 158,
        "title": (255, 255, 255),
        "highlight": (16, 28, 28),
        "accent": (64, 214, 180),
        "layout": "pill",
        "shadow": (0, 0, 0),
    },
}
THEME_ORDER: list[str] = ["dark", "warm", "ink", "fresh"]


def normalize_theme(theme: str | None) -> str:
    key = str(theme or "").strip().lower()
    return key if key in TEXT_THEMES else "dark"


def text_theme_list_api() -> list[dict[str, str]]:
    items = [{"key": "auto", "label": "自动轮换配色"}]
    items.extend(
        {"key": key, "label": str(TEXT_THEMES[key]["label"])} for key in THEME_ORDER
    )
    return items


DEFAULT_FONT = "sans"

# 旧代码只按粗细取字体时的兜底列表（默认黑体族）。
FONT_CANDIDATES: dict[str, list[str]] = {
    "bold": list(FONT_FAMILIES[DEFAULT_FONT]["files"]["bold"]),  # type: ignore[index]
    "regular": list(FONT_FAMILIES[DEFAULT_FONT]["files"]["regular"]),  # type: ignore[index]
}


def font_list() -> list[dict[str, str]]:
    """可选的开源字体族；字体文件缺失时仍列出，渲染时自动回退到黑体。"""
    return [
        {"key": key, "label": str(spec["label"])}
        for key, spec in FONT_FAMILIES.items()
    ]


def normalize_font(family: str | None) -> str:
    """未知字体 key 回退到默认黑体。"""
    key = str(family or "").strip()
    return key if key in FONT_FAMILIES else DEFAULT_FONT


def _face_index(path: str) -> int:
    """在 .ttc 字体集合里优先选简体中文字面，找不到就用第一个字面。"""
    if not path.lower().endswith(".ttc"):
        return 0
    for i in range(16):
        try:
            name = ImageFont.truetype(path, 20, index=i).getname()[0] or ""
        except OSError:
            break
        if name.endswith(" SC") or " SC " in name:
            return i
    return 0


@lru_cache(maxsize=32)
def find_font(weight: str = "bold", family: str = DEFAULT_FONT) -> tuple[str, int] | None:
    """返回 (字体文件, 字面索引)；可用 COVER_FONT_PATH / COVER_FONT_INDEX 覆盖。"""
    override = os.environ.get("COVER_FONT_PATH")
    if override and Path(override).is_file():
        try:
            index = int(os.environ.get("COVER_FONT_INDEX", "0"))
        except ValueError:
            index = 0
        return override, index
    family = normalize_font(family)
    files = FONT_FAMILIES[family]["files"]  # type: ignore[index]
    candidates = files.get(weight) or files.get("bold") or []  # type: ignore[union-attr]
    # 字体族缺失时回退到默认黑体族，保证叠字不因缺字体失败
    fallback = FONT_CANDIDATES.get(weight, FONT_CANDIDATES["bold"])
    for path in [*candidates, *fallback]:
        if Path(path).is_file():
            return path, _face_index(path)
    return None


def _load_font(
    weight: str, size: int, family: str = DEFAULT_FONT
) -> ImageFont.FreeTypeFont | None:
    found = find_font(weight, family)
    if not found:
        return None
    path, index = found
    try:
        return ImageFont.truetype(path, size, index=index)
    except OSError:
        return None


def wrap_text(text: str, font: ImageFont.FreeTypeFont, max_width: float) -> list[str]:
    """按像素宽度逐字折行（中文没有空格，逐字最稳）。"""
    cleaned = " ".join(str(text or "").split())
    if not cleaned:
        return []
    lines: list[str] = []
    current = ""
    for ch in cleaned:
        candidate = current + ch
        if current and font.getlength(candidate) > max_width:
            lines.append(current.rstrip())
            current = ch.lstrip()
        else:
            current = candidate
    if current.strip():
        lines.append(current.rstrip())
    return lines


def _fit_lines(
    text: str,
    weight: str,
    base_size: int,
    max_width: float,
    max_lines: int,
    family: str = DEFAULT_FONT,
) -> tuple[ImageFont.FreeTypeFont | None, list[str]]:
    """从 base_size 起逐步缩小字号，直到折行不超过 max_lines。"""
    text = " ".join(str(text or "").split())
    if not text:
        return None, []
    size = max(base_size, 12)
    min_size = max(int(base_size * 0.55), 12)
    font: ImageFont.FreeTypeFont | None = None
    lines: list[str] = []
    while True:
        font = _load_font(weight, size, family)
        if font is None:
            return None, []
        lines = wrap_text(text, font, max_width)
        if len(lines) <= max_lines or size <= min_size:
            break
        size = max(min_size, int(size * 0.9))
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        last = lines[-1]
        while last and font.getlength(last + "…") > max_width:
            last = last[:-1]
        lines[-1] = last.rstrip() + "…"
    return font, lines


_SIZE_RE = re.compile(r"^\s*(\d{2,5})\s*[xX×]\s*(\d{2,5})\s*$")


def parse_size(size: str) -> tuple[int, int] | None:
    """解析 "1880x800" 这类尺寸；非法或越界返回 None。"""
    match = _SIZE_RE.match(str(size or ""))
    if not match:
        return None
    width, height = int(match.group(1)), int(match.group(2))
    if not (16 <= width <= 8192 and 16 <= height <= 8192):
        return None
    return width, height


def normalize_cover_size(path: Path, size: str) -> tuple[int, int] | None:
    """把封面裁切/缩放到目标尺寸与比例（公众号主封面 2.35:1）。

    图片模型常忽略请求的尺寸，直接叠字会得到比例不对的图；这里用居中裁切
    保证最终文件宽高比准确，失败返回 None 保留原图。
    """
    target = parse_size(size)
    if target is None or not path.is_file():
        return None
    with Image.open(path) as src:
        if src.size == target:
            return target
        fmt = (src.format or "JPEG").upper()
        base = ImageOps.fit(src.convert("RGB"), target, method=Image.Resampling.LANCZOS)
    if fmt == "PNG":
        base.save(path, format="PNG")
    elif fmt == "WEBP":
        base.save(path, format="WEBP", quality=92)
    else:
        base.save(path, format="JPEG", quality=92)
    return target


def _text_max_width(width: int, height: int, pad: int) -> int:
    """横版封面文字只占左侧一栏（右侧留给画面主体），方形/竖版仍用整幅宽度。"""
    if width >= height * 1.6:
        return int(width * 0.54) - pad * 2
    return width - pad * 2


def render_cover_text(
    path: Path,
    *,
    title: str,
    highlight: str = "",
    font: str = DEFAULT_FONT,
    theme: str = "dark",
) -> bool:
    """把标题与正文关键信息画到封面图左上角，就地覆盖保存。

    参考公众号封面设计规范：信息放在上方/左上，避免底部（会被信息流标题遮挡）；
    不同主题给出不同的底色遮罩、文字配色和装饰元素，保证可读性的同时不千篇一律。
    关键信息是正文提炼出的短句/关键词，最多两行，不重复标题。
    """
    family = normalize_font(font)
    cfg = TEXT_THEMES[normalize_theme(theme)]
    layout = str(cfg["layout"])
    title = " ".join(str(title or "").split())
    highlight = " ".join(str(highlight or "").split())
    if not title and not highlight:
        return False

    with Image.open(path) as src:
        fmt = (src.format or "JPEG").upper()
        base = src.convert("RGB")
    width, height = base.size
    short_side = min(width, height)

    pad = int(short_side * 0.075)
    max_width = _text_max_width(width, height, pad)
    if max_width <= 0:
        return False

    bar_w = gap_x = 0
    if layout == "bar-left":
        bar_w = max(int(short_side * 0.014), 5)
        gap_x = max(int(short_side * 0.024), 10)
    rule_h = 0
    top_shift = 0
    if layout == "top-rule":
        rule_h = max(int(short_side * 0.018), 6)
        top_shift = rule_h + max(int(short_side * 0.03), 10)
    text_width = max_width - bar_w - gap_x

    title_size = max(int(short_side * 0.135), 16)
    # 关键信息在手机信息流里会被缩小到约 1/5，字号不能太小，最多折两行
    highlight_size = max(int(title_size * 0.55), 18)

    title_font, title_lines = _fit_lines(title, "bold", title_size, text_width, 2, family)
    if title_font is None and title:
        return False
    highlight_font, highlight_lines = _fit_lines(
        highlight, "regular", highlight_size, text_width, 2, family
    )
    if highlight_font is None:
        highlight_lines = []

    title_line_height = int(title_size * 1.22)
    highlight_line_height = int(highlight_size * 1.42)
    gap = int(title_size * 0.28) if title_lines and highlight_lines else 0

    total_height = (
        len(title_lines) * title_line_height + gap + len(highlight_lines) * highlight_line_height
    )
    top = pad
    text_top = top + top_shift
    text_bottom = min(text_top + total_height, height)
    bottom_deco = text_bottom
    if layout == "pill" and highlight_lines:
        pill_pad_y = max(int(highlight_size * 0.22), 4)
        bottom_deco = min(text_bottom + pill_pad_y, height)
    elif layout == "corner":
        bottom_deco = min(text_bottom + int(pad * 0.4), height)

    # 顶部半透明遮罩（底色随主题变化），文字区域下方渐隐
    fade_end = min(height, bottom_deco + pad)
    scrim_alpha = int(cfg["scrimAlpha"])  # type: ignore[arg-type]
    mask = Image.new("L", (width, height), 0)
    mask_draw = ImageDraw.Draw(mask)
    fade_span = max(fade_end - bottom_deco, 1)
    for y in range(fade_end):
        if y <= bottom_deco:
            alpha = scrim_alpha
        else:
            t = (y - bottom_deco) / fade_span
            alpha = int(scrim_alpha * (1 - t))
        mask_draw.line([(0, y), (width, y)], fill=alpha)
    scrim = Image.new("RGB", (width, height), cfg["scrim"])  # type: ignore[arg-type]
    base = Image.composite(scrim, base, mask)

    # 装饰元素画在半透明图层上再合成，避免盖住文字
    accent = cfg["accent"]
    overlay = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    text_x = pad + bar_w + gap_x
    block_w = max(
        [
            *(title_font.getlength(line) for line in title_lines),
            *(highlight_font.getlength(line) for line in highlight_lines if highlight_font),
        ]
        or [0]
    )
    if layout == "bar-left":
        od.rounded_rectangle(
            (pad, text_top, pad + bar_w, text_bottom),
            radius=bar_w // 2,
            fill=accent,
        )
    elif layout == "top-rule":
        rule_w = max(int(short_side * 0.2), 40)
        od.rounded_rectangle(
            (pad, top, pad + rule_w, top + rule_h),
            radius=rule_h // 2,
            fill=accent,
        )
    elif layout == "corner":
        arm = max(int(short_side * 0.055), 14)
        line_w = max(int(short_side * 0.009), 3)
        left = pad
        right = min(width - pad, int(text_x + block_w + pad * 0.4))
        b_top = top
        b_bottom = bottom_deco
        for cx, cy, dx, dy in (
            (left, b_top, 1, 1),
            (right, b_top, -1, 1),
            (left, b_bottom, 1, -1),
            (right, b_bottom, -1, -1),
        ):
            od.line([(cx, cy), (cx + dx * arm, cy)], fill=accent, width=line_w)
            od.line([(cx, cy), (cx, cy + dy * arm)], fill=accent, width=line_w)
    elif layout == "pill" and highlight_lines:
        pill_pad_x = max(int(highlight_size * 0.3), 6)
        pill_pad_y = max(int(highlight_size * 0.22), 4)
        pill_top = text_top + len(title_lines) * title_line_height + gap
        pill_bottom = min(pill_top + len(highlight_lines) * highlight_line_height, height)
        pill_left = max(0, text_x - pill_pad_x)
        pill_right = min(width, int(text_x + block_w + pill_pad_x))
        od.rounded_rectangle(
            (pill_left, pill_top, pill_right, pill_bottom),
            radius=max(int(highlight_size * 0.3), 6),
            fill=(*accent, 235),  # type: ignore[misc]
        )
    base = Image.alpha_composite(base.convert("RGBA"), overlay).convert("RGB")

    draw = ImageDraw.Draw(base)
    x = text_x
    y = text_top
    shadow = cfg.get("shadow")
    shadow_offset = max(1, int(short_side * 0.003))
    title_fill = cfg["title"]
    highlight_fill = cfg["highlight"]

    for line in title_lines:
        if shadow:
            draw.text((x + shadow_offset, y + shadow_offset), line, font=title_font, fill=shadow)  # type: ignore[arg-type]
        draw.text((x, y), line, font=title_font, fill=title_fill)  # type: ignore[arg-type]
        y += title_line_height
    if title_lines and highlight_lines:
        y += gap
    for line in highlight_lines:
        if shadow and layout != "pill":
            draw.text(
                (x + shadow_offset, y + shadow_offset),
                line,
                font=highlight_font,
                fill=shadow,  # type: ignore[arg-type]
            )
        draw.text((x, y), line, font=highlight_font, fill=highlight_fill)  # type: ignore[arg-type]
        y += highlight_line_height

    if fmt == "PNG":
        base.save(path, format="PNG")
    elif fmt in ("WEBP",):
        base.save(path, format="WEBP", quality=92)
    else:
        base.save(path, format="JPEG", quality=92)
    return True


def asset_path_for(url: str) -> Path | None:
    """把 /assets/xxx 映射回本地文件路径；远程地址或文件不存在返回 None。"""
    if not isinstance(url, str) or not url.startswith("/assets/"):
        return None
    name = url[len("/assets/") :]
    if not name or "/" in name or "\\" in name or name in (".", ".."):
        return None
    path = get_settings().data_dir / "assets" / name
    return path if path.is_file() else None


def apply_cover_size(url: str, size: str) -> tuple[int, int] | None:
    """把已落盘的封面图归一成目标尺寸；失败时保留原图，返回 None。"""
    path = asset_path_for(url)
    if path is None:
        return None
    try:
        return normalize_cover_size(path, size)
    except Exception as exc:  # noqa: BLE001 — 归一失败不影响封面可用
        logger.warning("封面尺寸归一失败（保留原图）：%s", exc)
        return None


def apply_cover_text(
    url: str,
    *,
    title: str,
    highlight: str = "",
    font: str = DEFAULT_FONT,
    theme: str = "dark",
) -> bool:
    """给已落盘的封面图叠加标题与正文关键信息。失败时保留原图，不中断封面生成。"""
    path = asset_path_for(url)
    if path is None:
        return False
    if not (str(title or "").strip() or str(highlight or "").strip()):
        return False
    try:
        return render_cover_text(
            path, title=title, highlight=highlight, font=font, theme=theme
        )
    except Exception as exc:  # noqa: BLE001 — 叠加失败不影响封面可用
        logger.warning("封面文字叠加失败（保留原图）：%s", exc)
        return False
