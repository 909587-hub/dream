"""图片生成与落盘（封面 / 章节示意图）。模型从 config 的 image 角色取，不写死。"""

from __future__ import annotations

import asyncio
import html as html_lib
import re
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from app.model_config import resolve_role
from app.services import usage as usage_service
from app.settings import get_settings

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MAX_DOWNLOAD_BYTES = 30 * 1024 * 1024
# 上游返回 5xx/429 或 HTML 错误页（网关/Cloudflare 超时）时自动重试
RETRY_DELAYS = (1.5, 4.0)


class ImageError(Exception):
    pass


def asset_dir() -> Path:
    d = get_settings().data_dir / "assets"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _response_snippet(text: str, limit: int = 160) -> str:
    """从错误响应里提取可读信息：HTML 错误页优先取 <title>，避免把整段 HTML 抛给用户。"""
    title = re.search(r"<title[^>]*>(.*?)</title>", text or "", flags=re.IGNORECASE | re.DOTALL)
    if title:
        plain = " ".join(html_lib.unescape(re.sub(r"<[^>]+>", " ", title.group(1))).split())
        if plain:
            return plain[:limit]
    plain = " ".join(re.sub(r"<[^>]+>", " ", text or "").split())
    return (plain or (text or "").strip())[:limit]


async def generate_image(
    *, prompt: str, size: str | None = None, ref_images: list[str] | None = None
) -> dict[str, Any]:
    r = resolve_role("image")
    if not r.api_key:
        raise ImageError(f"图片角色（{r.provider_name}）缺少 API Key")

    body: dict[str, Any] = {
        "model": r.model,
        "prompt": prompt,
        "size": size or r.size or "1800x1000",
        "response_format": "url",
    }
    if r.watermark is False:
        body["watermark"] = False
    refs = ref_images or []
    if refs:
        body["image"] = refs[0] if len(refs) == 1 else refs

    attempts = len(RETRY_DELAYS) + 1
    res: httpx.Response | None = None
    data: Any = None
    async with httpx.AsyncClient(timeout=300.0) as client:
        for attempt in range(attempts):
            last = attempt == attempts - 1
            try:
                res = await client.post(
                    f"{r.base_url}/images/generations",
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {r.api_key}",
                    },
                    json=body,
                )
            except httpx.HTTPError as e:
                if last:
                    raise ImageError(f"图片接口请求失败：{e}") from e
                await asyncio.sleep(RETRY_DELAYS[attempt])
                continue

            try:
                data = res.json()
            except ValueError:
                # 非 JSON 通常是上游网关/Cloudflare 的 HTML 错误页，值得重试
                if last:
                    raise ImageError(
                        f"图片接口返回非 JSON（HTTP {res.status_code}）："
                        f"{_response_snippet(res.text)}"
                    ) from None
                await asyncio.sleep(RETRY_DELAYS[attempt])
                continue

            if res.status_code >= 500 or res.status_code == 429:
                if not last:
                    await asyncio.sleep(RETRY_DELAYS[attempt])
                    continue
            break

    assert res is not None
    if not isinstance(data, dict):
        raise ImageError("图片接口返回格式异常")

    err = data.get("error")
    if err:
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise ImageError(str(msg or "图片生成失败"))
    if res.status_code >= 400:
        raise ImageError(f"图片接口 HTTP {res.status_code}：{_response_snippet(res.text)}")

    items = data.get("data") or []
    first = items[0] if items and isinstance(items[0], dict) else None
    if not first or not first.get("url"):
        raise ImageError("图片接口未返回 URL")

    input_tokens, output_tokens = usage_service.parse_usage(data.get("usage"))
    usage_service.record(
        "image", r.provider_name, r.model, input_tokens=input_tokens, output_tokens=output_tokens
    )

    return {
        "url": str(first["url"]),
        "size": first.get("size") or body["size"],
        "model": r.model,
    }


def _safe_origin(url: str) -> str:
    parts = urlsplit(url)
    if parts.scheme and parts.netloc:
        return f"{parts.scheme}://{parts.netloc}"
    return ""


def guess_ext(url: str) -> str:
    m = re.search(r"\.(jpe?g|png|webp|gif|avif)(?:[?#]|$)", url, flags=re.IGNORECASE)
    return "." + m.group(1).lower().replace("jpeg", "jpg") if m else ".jpg"


def _safe_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "_", name) or "image"


CONTENT_TYPE_EXT = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/gif": ".gif",
    "image/avif": ".avif",
}


def ext_for_content_type(content_type: str) -> str:
    ctype = (content_type or "").split(";")[0].strip().lower()
    return CONTENT_TYPE_EXT.get(ctype, ".jpg")


def save_asset_bytes(data: bytes, name: str, ext: str = ".jpg") -> str:
    """把图片字节直接落盘到 data/assets，返回可供前端访问的 /assets/xxx 路径。"""
    safe_ext = ext.lower() if re.match(r"^\.[a-z0-9]{1,5}$", ext.lower()) else ".jpg"
    dest = asset_dir() / f"{_safe_name(name)}{safe_ext}"
    tmp = dest.with_name(f"{dest.name}.{uuid4().hex}.tmp")
    try:
        tmp.write_bytes(data)
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)
    return f"/assets/{dest.name}"


async def download_asset(url: str, name: str) -> str:
    """把远程图片落盘到 data/assets，返回可供前端访问的 /assets/xxx 路径。"""
    if not re.match(r"^https?://", url, flags=re.IGNORECASE):
        raise ImageError("只支持下载 http(s) 图片")

    dest = asset_dir() / f"{_safe_name(name)}{guess_ext(url)}"
    headers = {"User-Agent": UA}
    origin = _safe_origin(url)
    if origin:
        headers["Referer"] = origin

    total = 0
    try:
        async with (
            httpx.AsyncClient(timeout=120.0, follow_redirects=True) as client,
            client.stream("GET", url, headers=headers) as res,
        ):
            if res.status_code >= 400:
                raise ImageError(f"下载失败 HTTP {res.status_code}")
            with dest.open("wb") as fh:
                async for chunk in res.aiter_bytes(65536):
                    total += len(chunk)
                    if total > MAX_DOWNLOAD_BYTES:
                        raise ImageError("图片过大")
                    fh.write(chunk)
    except httpx.HTTPError as e:
        raise ImageError(f"下载失败：{e}") from e
    except ImageError:
        dest.unlink(missing_ok=True)
        raise

    return f"/assets/{dest.name}"
