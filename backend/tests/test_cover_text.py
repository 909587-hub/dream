"""封面标题/副标题叠加单测。"""

from __future__ import annotations

from pathlib import Path
from typing import cast

import pytest
from PIL import Image, ImageFont

from app.pipeline import cover_text


def _has_font() -> bool:
    return cover_text.find_font("bold") is not None


def test_wrap_text_wraps_by_pixel_width() -> None:
    font = cast(ImageFont.FreeTypeFont, ImageFont.load_default(size=20))
    lines = cover_text.wrap_text("这是一段很长很长的标题文字用于测试折行", font, 100)
    assert len(lines) >= 2
    assert all(font.getlength(line) <= 100 for line in lines)
    assert "".join(lines) == "这是一段很长很长的标题文字用于测试折行"
    assert cover_text.wrap_text("   ", font, 100) == []


def test_asset_path_for_rejects_remote_and_traversal() -> None:
    assert cover_text.asset_path_for("https://cdn/x.jpg") is None
    assert cover_text.asset_path_for("/assets/../app.db") is None
    assert cover_text.asset_path_for("/assets/nope.jpg") is None
    assert cover_text.asset_path_for(None) is None  # type: ignore[arg-type]


@pytest.mark.skipif(not _has_font(), reason="系统缺少中文字体")
def test_render_cover_text_draws_title_and_highlight(tmp_path: Path) -> None:
    img = Image.new("RGB", (1200, 800), (200, 200, 200))
    path = tmp_path / "cover.png"
    img.save(path)

    assert cover_text.render_cover_text(path, title="文章标题", highlight="一句话关键信息")

    with Image.open(path) as out:
        assert out.size == (1200, 800)
        # 顶部被半透明深色遮罩压暗
        rgb = out.convert("RGB")
        bottom = rgb.getpixel((600, 790))
        top = rgb.getpixel((600, 10))
        assert isinstance(bottom, tuple) and isinstance(top, tuple)
        assert sum(top) < sum(bottom)
        # 文字区域出现接近纯白的像素
        brightest = out.convert("L").getextrema()[1]
        assert isinstance(brightest, int) and brightest > 240


@pytest.mark.skipif(not _has_font(), reason="系统缺少中文字体")
def test_render_cover_text_long_title_shrinks_and_truncates(tmp_path: Path) -> None:
    path = tmp_path / "cover.jpg"
    Image.new("RGB", (800, 600), (30, 30, 30)).save(path)

    long_title = "超长标题" * 80
    assert cover_text.render_cover_text(path, title=long_title, highlight="")

    font, lines = cover_text._fit_lines(long_title, "bold", 68, 680, 2)
    assert font is not None
    assert len(lines) <= 2
    assert lines[-1].endswith("…")


def test_render_cover_text_no_text_or_no_font(tmp_path: Path) -> None:
    path = tmp_path / "cover.jpg"
    Image.new("RGB", (400, 300), (0, 0, 0)).save(path)
    assert cover_text.render_cover_text(path, title="", highlight="") is False

    orig = cover_text.find_font
    cover_text.find_font = lambda weight="bold", family="sans": None  # type: ignore[assignment]
    try:
        assert cover_text.render_cover_text(path, title="标题", highlight="关键信息") is False
    finally:
        cover_text.find_font = orig


def test_apply_cover_text_missing_asset_is_noop() -> None:
    assert (
        cover_text.apply_cover_text("/assets/missing-cover.jpg", title="T", highlight="K") is False
    )
    assert cover_text.apply_cover_text("https://cdn/x.jpg", title="T", highlight="K") is False


def test_parse_size_accepts_and_rejects() -> None:
    assert cover_text.parse_size("1880x800") == (1880, 800)
    assert cover_text.parse_size(" 900 × 383 ") == (900, 383)
    assert cover_text.parse_size("") is None
    assert cover_text.parse_size("abc") is None
    assert cover_text.parse_size("10x10") is None
    assert cover_text.parse_size("99999x800") is None


def test_normalize_cover_size_crops_to_wechat_ratio(tmp_path: Path) -> None:
    path = tmp_path / "cover.jpg"
    Image.new("RGB", (1800, 1000), (200, 200, 200)).save(path)

    assert cover_text.normalize_cover_size(path, "1880x800") == (1880, 800)
    with Image.open(path) as out:
        assert out.size == (1880, 800)
        assert out.format == "JPEG"

    # 已经是目标尺寸时不重复编码
    assert cover_text.normalize_cover_size(path, "1880x800") == (1880, 800)


def test_normalize_cover_size_handles_png_and_invalid_target(tmp_path: Path) -> None:
    path = tmp_path / "cover.png"
    Image.new("RGB", (500, 500), (10, 20, 30)).save(path)
    assert cover_text.normalize_cover_size(path, "not-a-size") is None
    assert cover_text.normalize_cover_size(tmp_path / "missing.png", "1880x800") is None
    assert cover_text.normalize_cover_size(path, "1080x1080") == (1080, 1080)
    with Image.open(path) as out:
        assert out.size == (1080, 1080)
        assert out.format == "PNG"


def test_apply_cover_size_missing_asset_is_noop() -> None:
    assert cover_text.apply_cover_size("/assets/missing-cover.jpg", "1880x800") is None
    assert cover_text.apply_cover_size("https://cdn/x.jpg", "1880x800") is None


def test_text_column_leaves_right_side_for_subject() -> None:
    pad = 60
    wide = cover_text._text_max_width(1880, 800, pad)
    assert wide > 0
    assert wide < 1880 * 0.54
    # 方形/竖版不限制在左栏
    assert cover_text._text_max_width(1080, 1080, pad) == 1080 - pad * 2
    assert cover_text._text_max_width(1440, 1920, pad) == 1440 - pad * 2


@pytest.mark.skipif(not _has_font(), reason="系统缺少中文字体")
def test_render_cover_text_keeps_title_in_left_column(tmp_path: Path) -> None:
    path = tmp_path / "wide.png"
    Image.new("RGB", (1880, 800), (40, 40, 40)).save(path)

    assert cover_text.render_cover_text(
        path, title="人形机器人年出货预计跃至5万台，量产之后才是真考验", highlight="关键信息"
    )
    with Image.open(path) as out:
        gray = out.convert("L")
        brightest_x = max(
            (x for x in range(0, gray.width, 4) if gray.getpixel((x, 20)) > 240),
            default=0,
        )
        # 文字不越过左侧栏（约 54% 宽度），右侧主体区域保持干净
        assert brightest_x < int(gray.width * 0.54)


def test_bundled_open_source_fonts_are_available_and_distinct() -> None:
    """内置的 OFL 字体随仓库分发，保证本地和 Docker 都能用多种字体。"""
    keys = [f["key"] for f in cover_text.font_list()]
    assert keys == [
        "sans",
        "serif",
        "kai",
        "brush",
        "xiaowei",
        "smiley",
        "huangyou",
        "kuaile",
        "longcang",
    ]
    bundled = ("brush", "xiaowei", "smiley", "huangyou", "kuaile", "longcang")
    for key in bundled:
        found = cover_text.find_font("bold", key)
        assert found is not None, f"缺少内置字体 {key}"
        assert Path(found[0]).is_file()
    paths = {cover_text.find_font("bold", k)[0] for k in bundled}  # type: ignore[index]
    assert len(paths) == len(bundled)

    assert cover_text.normalize_font("bogus") == "sans"
    assert cover_text.normalize_font(None) == "sans"
    assert cover_text.normalize_font("kai") == "kai"


@pytest.mark.skipif(not _has_font(), reason="系统缺少中文字体")
@pytest.mark.parametrize(
    "family",
    ["sans", "serif", "kai", "brush", "xiaowei", "smiley", "huangyou", "kuaile", "longcang"],
)
def test_render_cover_text_with_each_font_family(tmp_path: Path, family: str) -> None:
    path = tmp_path / f"{family}.png"
    Image.new("RGB", (1200, 800), (210, 210, 210)).save(path)
    assert cover_text.render_cover_text(
        path, title="开源字体封面", highlight="免费商用", font=family
    )
    with Image.open(path) as out:
        assert out.size == (1200, 800)
        assert out.convert("L").getextrema()[1] > 240


def test_cover_settings_resolves_font_by_style() -> None:
    from app.pipeline import cover

    assert cover.cover_settings({"style": "editorial"})["font"] == "serif"
    assert cover.cover_settings({"style": "photo"})["font"] == "sans"
    assert cover.cover_settings({"style": "tech"})["font"] == "smiley"
    assert cover.cover_settings({"style": "minimal"})["font"] == "xiaowei"
    # 显式指定字体优先于风格默认，未知字体回退到风格默认
    assert cover.cover_settings({"style": "photo", "font": "brush"})["font"] == "brush"
    assert cover.cover_settings({"style": "photo", "font": "bogus"})["font"] == "sans"
    assert cover.cover_settings({"font": "bogus"})["fontKey"] == "auto"
    assert cover.cover_settings({"font": "brush"})["fontRequested"] == "brush"
    assert cover.cover_settings({})["fontRequested"] == "auto"
    assert cover.cover_settings({})["styleKey"] == "auto"
    assert cover.cover_settings({"style": "auto"})["styleKey"] == "auto"
    assert cover.cover_settings({"style": "unknown"})["styleKey"] == "editorial"


def test_text_theme_catalog_and_normalize() -> None:
    keys = [t["key"] for t in cover_text.text_theme_list_api()]
    assert keys == ["auto", "dark", "warm", "ink", "fresh"]
    assert cover_text.normalize_theme("warm") == "warm"
    assert cover_text.normalize_theme("bogus") == "dark"
    assert cover_text.normalize_theme(None) == "dark"


def test_cover_settings_resolves_text_theme() -> None:
    from app.pipeline import cover

    assert cover.cover_settings({})["textTheme"] == "auto"
    assert cover.cover_settings({"textTheme": "warm"})["textTheme"] == "warm"
    assert cover.cover_settings({"textTheme": "bogus"})["textTheme"] == "auto"


@pytest.mark.skipif(not _has_font(), reason="系统缺少中文字体")
@pytest.mark.parametrize("theme", ["dark", "warm", "ink", "fresh"])
def test_render_cover_text_with_each_theme(tmp_path: Path, theme: str) -> None:
    path = tmp_path / f"theme-{theme}.png"
    Image.new("RGB", (1200, 800), (190, 190, 190)).save(path)
    assert cover_text.render_cover_text(
        path,
        title="配色与装饰主题",
        highlight="关键信息 2026",
        theme=theme,
    )
    with Image.open(path) as out:
        assert out.size == (1200, 800)
        extrema = out.convert("L").getextrema()
        if theme == "ink":
            # 浅色底配深色字
            assert extrema[0] < 60
        else:
            assert extrema[1] > 200
