"""图片生成与落盘测试（respx 拦截 HTTP）。"""

from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest
import respx

from app.providers import image as image_mod
from app.providers.image import (
    ImageError,
    download_asset,
    ext_for_content_type,
    generate_image,
    guess_ext,
    save_asset_bytes,
)

ARK_IMAGES = "https://ark.cn-beijing.volces.com/api/v3/images/generations"


@pytest.fixture
def ark_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "test-key")


async def test_generate_image_missing_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    with pytest.raises(ImageError) as ei:
        await generate_image(prompt="画一只猫")
    assert str(ei.value) == "图片角色（ark）缺少 API Key"


@respx.mock
async def test_generate_image_request_and_response(ark_key: None) -> None:
    route = respx.post(ARK_IMAGES).mock(
        return_value=httpx.Response(
            200, json={"data": [{"url": "https://cdn.example.com/gen.png", "size": "1600x900"}]}
        )
    )
    img = await generate_image(prompt="画一只猫", size="1600x900", ref_images=["https://a/1.jpg"])
    assert img == {
        "url": "https://cdn.example.com/gen.png",
        "size": "1600x900",
        "model": "doubao-seedream-5-0-flash-260915",
    }
    req = route.calls.last.request
    assert req.headers["authorization"] == "Bearer test-key"
    body = json.loads(req.content)
    assert body == {
        "model": "doubao-seedream-5-0-flash-260915",
        "prompt": "画一只猫",
        "size": "1600x900",
        "response_format": "url",
        "watermark": False,
        "image": "https://a/1.jpg",
    }

    # 默认尺寸取角色配置；多张参考图传数组
    await generate_image(prompt="p", ref_images=["https://a/1.jpg", "https://a/2.jpg"])
    body = json.loads(route.calls.last.request.content)
    assert body["size"] == "2048x1152"
    assert body["image"] == ["https://a/1.jpg", "https://a/2.jpg"]

    await generate_image(prompt="p")
    body = json.loads(route.calls.last.request.content)
    assert "image" not in body


@respx.mock
async def test_generate_image_errors(ark_key: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_mod, "RETRY_DELAYS", ())
    respx.post(ARK_IMAGES).mock(
        return_value=httpx.Response(400, json={"error": {"message": "内容不合规"}})
    )
    with pytest.raises(ImageError, match="内容不合规"):
        await generate_image(prompt="p")

    respx.post(ARK_IMAGES).mock(return_value=httpx.Response(200, text="not json"))
    with pytest.raises(ImageError, match="返回非 JSON"):
        await generate_image(prompt="p")

    respx.post(ARK_IMAGES).mock(return_value=httpx.Response(200, json={"data": [{}]}))
    with pytest.raises(ImageError, match="未返回 URL"):
        await generate_image(prompt="p")


def test_guess_ext() -> None:
    assert guess_ext("https://x/a.JPEG?x=1") == ".jpg"
    assert guess_ext("https://x/a.webp#f") == ".webp"
    assert guess_ext("https://x/a.png") == ".png"
    assert guess_ext("https://x/a") == ".jpg"


@respx.mock
async def test_download_asset(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_mod, "asset_dir", lambda: tmp_path)
    route = respx.get("https://cdn.example.com/a/b.png?x=1").mock(
        return_value=httpx.Response(200, content=b"IMGDATA")
    )
    path = await download_asset("https://cdn.example.com/a/b.png?x=1", "cover-1")
    assert path == "/assets/cover-1.png"
    assert (tmp_path / "cover-1.png").read_bytes() == b"IMGDATA"
    assert route.calls.last.request.headers["referer"] == "https://cdn.example.com"

    # 未知扩展名落到 .jpg；非法名字字符被替换
    respx.get("https://cdn.example.com/noext").mock(return_value=httpx.Response(200, content=b"x"))
    path2 = await download_asset("https://cdn.example.com/noext", "a/b c")
    assert path2 == "/assets/a_b_c.jpg"


@respx.mock
async def test_download_asset_errors(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_mod, "asset_dir", lambda: tmp_path)
    with pytest.raises(ImageError, match="只支持下载"):
        await download_asset("ftp://x/a.png", "n")

    respx.get("https://cdn.example.com/404.png").mock(return_value=httpx.Response(404, text="no"))
    with pytest.raises(ImageError, match="下载失败 HTTP 404"):
        await download_asset("https://cdn.example.com/404.png", "n")
    assert list(tmp_path.iterdir()) == []


def test_ext_for_content_type() -> None:
    assert ext_for_content_type("image/jpeg") == ".jpg"
    assert ext_for_content_type("image/PNG; charset=binary") == ".png"
    assert ext_for_content_type("image/webp") == ".webp"
    assert ext_for_content_type("application/octet-stream") == ".jpg"
    assert ext_for_content_type("") == ".jpg"


def test_save_asset_bytes(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(image_mod, "asset_dir", lambda: tmp_path)
    path = save_asset_bytes(b"DATA", "research-img1", ".png")
    assert path == "/assets/research-img1.png"
    assert (tmp_path / "research-img1.png").read_bytes() == b"DATA"
    assert list(tmp_path.iterdir()) == [tmp_path / "research-img1.png"]

    # 非法名字字符被替换；非法扩展名回退 .jpg
    path2 = save_asset_bytes(b"X", "a/b c", ".exe!")
    assert path2 == "/assets/a_b_c.jpg"
    assert (tmp_path / "a_b_c.jpg").read_bytes() == b"X"


@respx.mock
async def test_generate_image_retries_html_error_page(
    ark_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(image_mod, "RETRY_DELAYS", (0.0, 0.0))
    html_page = (
        "<!DOCTYPE html><html><head><title>502 Bad Gateway</title></head>"
        "<body><h1>Bad gateway</h1></body></html>"
    )
    route = respx.post(ARK_IMAGES).mock(
        side_effect=[
            httpx.Response(502, text=html_page),
            httpx.Response(200, json={"data": [{"url": "https://cdn/ok.png"}]}),
        ]
    )
    img = await generate_image(prompt="p")
    assert img["url"] == "https://cdn/ok.png"
    assert route.call_count == 2


@respx.mock
async def test_generate_image_html_error_message_is_readable(
    ark_key: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(image_mod, "RETRY_DELAYS", (0.0,))
    html_page = (
        "<!DOCTYPE html><html><head><title>502 Bad Gateway</title></head>"
        "<body>" + "<p>cloudflare</p>" * 100 + "</body></html>"
    )
    route = respx.post(ARK_IMAGES).mock(return_value=httpx.Response(502, text=html_page))
    with pytest.raises(ImageError) as ei:
        await generate_image(prompt="p")
    msg = str(ei.value)
    assert "返回非 JSON（HTTP 502）" in msg
    assert "502 Bad Gateway" in msg
    assert "<html" not in msg and len(msg) < 220
    assert route.call_count == 2
