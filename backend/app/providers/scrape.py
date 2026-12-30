"""网页正文、原图抓取与校验。

- 抓取前做 SSRF 防护：只允许 http(s)，DNS 解析结果必须全部是公网地址；
  手动跟随重定向并逐跳校验；限制响应体大小。
- BeautifulSoup + lxml 解析 HTML，提取正文文本、og:image / figure+figcaption / img（含 srcset）。
- 图片宽高直接读文件头（PNG/GIF/WebP/JPEG），不依赖图像库。
"""

from __future__ import annotations

import ipaddress
import re
import socket
from typing import Any
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup, Tag

UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
)
MAX_HTML_BYTES = 4 * 1024 * 1024
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_PAGE_TEXT = 50000
MAX_REDIRECTS = 3

NOISE_TAGS = (
    "script",
    "style",
    "noscript",
    "template",
    "svg",
    "iframe",
    "form",
    "nav",
    "footer",
    "header",
    "aside",
    "button",
    "input",
    "select",
    "textarea",
)
TEXT_BLOCK_TAGS = ("h1", "h2", "h3", "h4", "h5", "h6", "p", "blockquote", "li", "pre")

# 只在“边界”上匹配垃圾词：整词 logo / icon 命中，但 moblogo 这类路径段不误伤
JUNK_RE = re.compile(
    r"(?<![a-z0-9])(sprite|logo|icon|favicon|avatar|placeholder|blank|spacer|pixel|"
    r"tracking|advert|banner|qrcode|watermark|emoji|button)(?![a-z0-9])",
    re.IGNORECASE,
)
THUMB_RE = re.compile(r"[_-](\d{1,3})x(\d{1,3})\.", re.IGNORECASE)
SVG_RE = re.compile(r"\.svg(?:[?#]|$)", re.IGNORECASE)
IMG_EXT_RE = re.compile(r"\.(?:jpe?g|png|webp|gif|bmp|avif)(?:[?#]|$)", re.IGNORECASE)


class ScrapeBlocked(Exception):
    """请求被安全策略拦截（内网地址、协议不支持、响应过大等）。"""


# ---------- SSRF 防护 ----------


def _resolve_host(host: str) -> list[str]:
    infos = socket.getaddrinfo(host, None, proto=socket.IPPROTO_TCP)
    return list({str(info[4][0]) for info in infos})


def is_public_ip(ip: str) -> bool:
    try:
        addr = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return bool(addr.is_global)


# Clash / Surge 等 TUN 代理的 fake-IP 模式会把域名解析到 198.18.0.0/15，
# 实际连接由代理转发到真实目标；只对域名解析结果放行，字面量 IP 仍然拦截。
_FAKE_IP_NET = ipaddress.ip_network("198.18.0.0/15")


def is_fake_proxy_ip(ip: str) -> bool:
    try:
        return ipaddress.ip_address(ip) in _FAKE_IP_NET
    except ValueError:
        return False


def assert_public_url(url: str) -> None:
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise ScrapeBlocked(f"不支持的协议：{parts.scheme or '（空）'}")
    host = parts.hostname
    if not host:
        raise ScrapeBlocked("缺少主机名")

    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        if not is_public_ip(host):
            raise ScrapeBlocked(f"拒绝访问内网地址：{host}")
        return

    try:
        ips = _resolve_host(host)
    except OSError as e:
        raise ScrapeBlocked(f"域名解析失败：{host}") from e
    if not ips:
        raise ScrapeBlocked(f"域名解析失败：{host}")
    for ip in ips:
        if not is_public_ip(ip) and not is_fake_proxy_ip(ip):
            raise ScrapeBlocked(f"拒绝访问内网地址：{host} -> {ip}")


async def _bounded_get(
    url: str,
    *,
    headers: dict[str, str],
    timeout: float,
    max_bytes: int,
) -> tuple[int, httpx.Headers, bytes, str]:
    """带 SSRF 校验、重定向逐跳校验和大小上限的 GET。"""
    merged_headers = {"User-Agent": UA, **headers}
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            assert_public_url(current)
            async with client.stream("GET", current, headers=merged_headers) as res:
                if res.status_code in (301, 302, 303, 307, 308) and res.headers.get("location"):
                    current = urljoin(current, res.headers["location"])
                    continue
                buf = bytearray()
                async for chunk in res.aiter_bytes(65536):
                    buf.extend(chunk)
                    if len(buf) > max_bytes:
                        raise ScrapeBlocked("响应体过大")
                return res.status_code, res.headers, bytes(buf), current
        raise ScrapeBlocked("重定向次数过多")


# ---------- 网页原图提取 ----------


def _decode_body(body: bytes, content_type: str) -> str:
    m = re.search(r"charset=([\w-]+)", content_type, re.IGNORECASE)
    encoding = m.group(1) if m else "utf-8"
    try:
        return body.decode(encoding, errors="replace")
    except LookupError:
        return body.decode("utf-8", errors="replace")


async def _fetch_html(url: str) -> tuple[str, str]:
    status, headers, body, final_url = await _bounded_get(
        url,
        headers={"Accept": "text/html,application/xhtml+xml"},
        timeout=30.0,
        max_bytes=MAX_HTML_BYTES,
    )
    if status >= 400:
        raise ScrapeBlocked(f"HTTP {status}")
    ctype = headers.get("content-type", "")
    if "html" not in ctype:
        raise ScrapeBlocked(f"非 HTML 页面（{ctype}）")
    return _decode_body(body, ctype), final_url


def _meta_value(soup: BeautifulSoup, prop: str) -> str:
    for attr in ("property", "name"):
        tag = soup.find("meta", attrs={attr: prop})
        if tag and tag.get("content"):
            return str(tag["content"]).strip()
    return ""


def _attr_str(value: Any) -> str:
    if isinstance(value, list):
        return " ".join(str(v) for v in value)
    return str(value) if value is not None else ""


LAZY_ATTRS = (
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-actualsrc",
    "data-original-src",
    "data-url",
)
SKIP_SRC_RE = re.compile(r"^(data:|javascript:|about:|#)", re.IGNORECASE)


def _pick_img_src(tag: Tag) -> str:
    """优先取懒加载的真实大图，其次取 srcset 最大图，最后回退到 src。"""
    for attr in ("srcset", "data-srcset"):
        picked = first_from_srcset(_attr_str(tag.get(attr)))
        if picked and not SKIP_SRC_RE.match(picked.strip()):
            return picked
    for attr in LAZY_ATTRS:
        value = _attr_str(tag.get(attr)).strip()
        if value and not SKIP_SRC_RE.match(value):
            return value
    src = _attr_str(tag.get("src")).strip()
    if src and not SKIP_SRC_RE.match(src):
        return src
    # 占位图（src 为 data: 空图）把真实图片地址放在 alt / title 里
    for attr in ("alt", "title"):
        value = _attr_str(tag.get(attr)).strip()
        if value and IMG_EXT_RE.search(value) and re.match(
            r"^(?:https?:)?//", value, re.IGNORECASE
        ):
            return value
    return ""


def _is_tiny_img_tag(tag: Tag) -> bool:
    for attr in ("width", "height"):
        raw = _attr_str(tag.get(attr)).strip().lower().removesuffix("px")
        if raw.isdigit() and int(raw) < 100:
            return True
    return False


def _in_page_chrome(tag: Tag) -> bool:
    for parent in tag.parents:
        if isinstance(parent, Tag) and parent.name in ("header", "nav", "footer", "aside"):
            return True
    return False


def _img_srcs(container: Tag | BeautifulSoup) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for tag in container.find_all("img"):
        if _in_page_chrome(tag) or _is_tiny_img_tag(tag):
            continue
        src = _pick_img_src(tag)
        if src:
            out.append((src, _attr_str(tag.get("alt"))))
    for source in container.find_all("source"):
        if _in_page_chrome(source):
            continue
        src = first_from_srcset(
            _attr_str(source.get("srcset")) or _attr_str(source.get("data-srcset"))
        )
        if src and not SKIP_SRC_RE.match(src.strip()):
            out.append((src, ""))
    return out


# 懒加载图片常挂在非 <img> 容器上（div / a / span 的 data-original 等）
CONTAINER_LAZY_ATTRS = (
    "data-src",
    "data-original",
    "data-lazy-src",
    "data-actualsrc",
    "data-original-src",
    "data-bg",
    "data-background",
    "data-background-image",
)
BG_URL_RE = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)", re.IGNORECASE)


def _style_bg_urls(style: str) -> list[str]:
    if "url(" not in (style or "").lower():
        return []
    return [
        m.group(1).strip()
        for m in BG_URL_RE.finditer(style)
        if m.group(1).strip() and not m.group(1).strip().startswith("data:")
    ]


def _container_img_srcs(container: Tag | BeautifulSoup) -> list[tuple[str, str]]:
    """非 <img> 元素上的懒加载图与 CSS 背景图。

    只收带图片扩展名的地址，避免把 data-url 里的文章链接当成图片；按文档顺序输出。
    """
    out: list[tuple[str, str]] = []

    def is_candidate(tag: Tag) -> bool:
        return bool(tag.get("style")) or any(tag.get(attr) for attr in CONTAINER_LAZY_ATTRS)

    for tag in container.find_all(is_candidate):
        if not isinstance(tag, Tag) or tag.name in ("img", "source", "script", "style"):
            continue
        if _in_page_chrome(tag) or _is_tiny_img_tag(tag):
            continue
        alt = _attr_str(tag.get("alt"))
        for attr in CONTAINER_LAZY_ATTRS:
            value = _attr_str(tag.get(attr)).strip()
            if not value or SKIP_SRC_RE.match(value):
                continue
            if IMG_EXT_RE.search(value):
                out.append((value, alt))
                break
        for value in _style_bg_urls(_attr_str(tag.get("style"))):
            if IMG_EXT_RE.search(value):
                out.append((value, ""))
    return out


# 正文图常内嵌在 <script> 里的 JSON（编辑器数据、服务端渲染状态），HTML 里没有 <img>
SCRIPT_IMG_RE = re.compile(
    r"(?:https?:)?//[^\s\"'<>()\\]+?\.(?:jpe?g|png|webp|gif|bmp|avif)(?:\?[^\s\"'<>()\\]*)?",
    re.IGNORECASE,
)


def _script_img_srcs(container: Tag | BeautifulSoup) -> list[tuple[str, str]]:
    out: list[tuple[str, str]] = []
    for script in container.find_all("script"):
        if not isinstance(script, Tag) or script.get("src"):
            continue
        text = script.string or script.get_text() or ""
        if not text or not IMG_EXT_RE.search(text):
            continue
        # JSON 里转义的斜杠还原后再匹配
        text = text.replace("\\/", "/")
        for m in SCRIPT_IMG_RE.finditer(text):
            out.append((m.group(0), ""))
    return out


def first_from_srcset(srcset: str) -> str:
    """srcset 取宽度最大的那张。"""
    if not srcset:
        return ""
    parts: list[tuple[str, int]] = []
    for part in srcset.split(","):
        tokens = part.strip().split()
        if not tokens:
            continue
        url = tokens[0]
        # 与 JS parseInt(token, 10) 一致：取前导整数，"400w" → 400
        m = re.match(r"\s*[+-]?\d+", tokens[1]) if len(tokens) > 1 else None
        width = int(m.group(0)) if m else 0
        parts.append((url, width))
    if not parts:
        return ""
    return sorted(parts, key=lambda x: x[1], reverse=True)[0][0]


def absolutize(src: str, base: str) -> str:
    if not src:
        return ""
    s = src.strip()
    if s.startswith("data:"):
        return ""
    try:
        return urljoin(base, s)
    except ValueError:
        return ""


def looks_like_content_image(url: str) -> bool:
    if not re.match(r"^https?:", url, re.IGNORECASE):
        return False
    try:
        path = urlsplit(url).path or ""
    except ValueError:
        return False
    # 按路径段匹配垃圾词，避免整条 URL 误伤（如 /moblogo/ 路径段）
    for segment in path.split("/"):
        if segment and JUNK_RE.search(segment):
            return False
    if SVG_RE.search(url):
        return False
    # 形如 _60x60. / -100x100. 的缩略图
    return not THUMB_RE.search(path)


def host_of(url: str) -> str:
    try:
        hostname = urlsplit(url).hostname or ""
    except ValueError:
        return ""
    return hostname.removeprefix("www.")


def origin_of(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if not parts.scheme or not parts.netloc:
        return ""
    return f"{parts.scheme}://{parts.netloc}"


def decode_entities(s: str) -> str:
    s = s or ""
    s = re.sub(r"&#0?39;", "'", s)
    return (
        s.replace("&quot;", '"')
        .replace("&apos;", "'")
        .replace("&nbsp;", " ")
        .replace("&ldquo;", '"')
        .replace("&rdquo;", '"')
        .replace("&mdash;", "—")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&amp;", "&")
    )


def parse_images(html: str, final_url: str, *, limit: int = 8) -> list[dict[str, Any]]:
    soup = BeautifulSoup(html, "lxml")

    title_tag = soup.find("title")
    raw_title = _meta_value(soup, "og:title") or (
        title_tag.get_text(" ", strip=True) if title_tag else ""
    )
    page_title = decode_entities(raw_title).strip()
    site_name = decode_entities(_meta_value(soup, "og:site_name") or host_of(final_url))

    found: dict[str, dict[str, Any]] = {}

    def add(raw: str, caption: str) -> None:
        abs_url = absolutize(raw, final_url)
        if not abs_url or not looks_like_content_image(abs_url):
            return
        prev = found.get(abs_url)
        if prev is not None:
            if not prev["caption"] and caption:
                prev["caption"] = caption.strip()[:200]
            return
        found[abs_url] = {
            "imageUrl": abs_url,
            "pageUrl": final_url,
            "pageTitle": page_title,
            "siteName": site_name,
            "caption": (caption or "").strip()[:200],
        }

    # 1) og:image / twitter:image —— 媒体给出的首图，优先提取
    for key in ("og:image", "og:image:secure_url", "twitter:image", "twitter:image:src"):
        v = _meta_value(soup, key)
        if v:
            add(v, page_title)

    # 2) <figure> 里的图 + <figcaption>
    for fig in soup.find_all("figure"):
        cap_tag = fig.find("figcaption")
        cap = decode_entities(cap_tag.get_text(" ", strip=True)) if cap_tag is not None else ""
        for src, _alt in _img_srcs(fig):
            add(src, cap)

    # 3) 正文里的普通 <img>
    for src, alt in _img_srcs(soup):
        add(src, decode_entities(alt))

    # 4) 非 <img> 容器上的懒加载图与 CSS 背景图
    for src, alt in _container_img_srcs(soup):
        add(src, decode_entities(alt))

    # 5) <script> 内嵌 JSON 里的正文图
    for src, alt in _script_img_srcs(soup):
        add(src, "")

    return list(found.values())[:limit]


async def extract_images(url: str, *, limit: int = 8) -> list[dict[str, Any]]:
    """从一个网页里提取候选原图。失败返回空列表。"""
    try:
        html, final_url = await _fetch_html(url)
    except (ScrapeBlocked, httpx.HTTPError, OSError, ValueError):
        return []
    return parse_images(html, final_url, limit=limit)


# ---------- 网页正文提取 ----------


def _clean_line(text: str) -> str:
    return re.sub(r"[\s\u00a0]+", " ", text or "").strip()


def _content_root(soup: BeautifulSoup) -> Tag | BeautifulSoup:
    """选出最像正文的容器：优先 article/main，其次是段落文本最多的区块。"""
    preferred: list[Tag] = []
    for tag in soup.find_all(["article", "main"]):
        if isinstance(tag, Tag):
            preferred.append(tag)
    role_main = soup.find(attrs={"role": "main"})
    if isinstance(role_main, Tag):
        preferred.append(role_main)

    def p_text(tag: Tag) -> str:
        return "".join(p.get_text("", strip=True) for p in tag.find_all("p"))

    best_pref: Tag | None = None
    best_pref_len = 0
    for tag in preferred:
        length = len(p_text(tag))
        if length > best_pref_len:
            best_pref, best_pref_len = tag, length
    if best_pref is not None and best_pref_len >= 150:
        return best_pref

    # 没有语义标签时，取包含段落文本最多的 div/section；同分取更内层的小容器
    best: Tag | None = None
    best_score: tuple[int, int] = (0, 0)
    for tag in soup.find_all(["div", "section"]):
        if not isinstance(tag, Tag):
            continue
        length = len(p_text(tag))
        if length == 0:
            continue
        depth = len(list(tag.parents))
        score = (length, depth)
        if score > best_score:
            best, best_score = tag, score
    if best is not None:
        return best
    return soup.body or soup


def parse_page(html: str, final_url: str, *, image_limit: int = 4) -> dict[str, Any]:
    """从 HTML 提取页面标题、正文纯文本与候选配图。"""
    soup = BeautifulSoup(html, "lxml")
    title_tag = soup.find("title")
    raw_title = _meta_value(soup, "og:title") or (
        title_tag.get_text(" ", strip=True) if title_tag else ""
    )
    title = decode_entities(raw_title).strip()
    site_name = decode_entities(_meta_value(soup, "og:site_name") or host_of(final_url))
    images = parse_images(html, final_url, limit=image_limit)

    for tag in soup(NOISE_TAGS):
        tag.decompose()
    root = _content_root(soup)

    lines: list[str] = []
    seen: set[str] = set()
    for block in root.find_all(TEXT_BLOCK_TAGS):
        if not isinstance(block, Tag):
            continue
        # 嵌套块（如 blockquote > p、li > p）只保留外层，避免重复
        parent_block = any(
            isinstance(p, Tag) and p.name in TEXT_BLOCK_TAGS for p in block.parents if p is not root
        )
        if parent_block:
            continue
        text = _clean_line(block.get_text(" ", strip=True))
        if len(text) < 2 or text in seen:
            continue
        seen.add(text)
        lines.append(text)

    if not lines:
        fallback = root.get_text("\n", strip=True)
        lines = [line for line in (_clean_line(x) for x in fallback.splitlines()) if len(line) >= 2]

    full_text = "\n\n".join(lines)
    text_length = len(full_text)
    truncated = text_length > MAX_PAGE_TEXT
    if truncated:
        full_text = full_text[:MAX_PAGE_TEXT].rstrip()
    return {
        "url": final_url,
        "title": title,
        "siteName": site_name,
        "text": full_text,
        "textLength": text_length,
        "truncated": truncated,
        "images": images,
    }


async def fetch_page(url: str, *, image_limit: int = 4) -> dict[str, Any]:
    """抓取一个网页并解析正文与配图。失败返回 {ok: False, reason}，不抛异常。"""
    try:
        html, final_url = await _fetch_html(url)
    except ScrapeBlocked as e:
        return {"ok": False, "reason": str(e)}
    except httpx.TimeoutException:
        return {"ok": False, "reason": "抓取超时"}
    except (httpx.HTTPError, OSError, ValueError) as e:
        return {"ok": False, "reason": str(e) or type(e).__name__}
    page = parse_page(html, final_url, image_limit=image_limit)
    return {"ok": True, **page}


# ---------- 图片探测与文件头解析 ----------


def image_size(buf: bytes) -> dict[str, int] | None:
    """读 JPEG / PNG / GIF / WebP 文件头拿宽高，不依赖图像库。"""
    n = len(buf)
    # PNG
    if n > 24 and buf[0:4] == b"\x89PNG":
        return {
            "width": int.from_bytes(buf[16:20], "big"),
            "height": int.from_bytes(buf[20:24], "big"),
        }
    # GIF
    if n > 10 and buf[0:3] == b"GIF":
        return {
            "width": int.from_bytes(buf[6:8], "little"),
            "height": int.from_bytes(buf[8:10], "little"),
        }
    # WebP (VP8X / VP8 / VP8L)
    if n > 30 and buf[0:4] == b"RIFF" and buf[8:12] == b"WEBP":
        fmt = buf[12:16]
        if fmt == b"VP8X":
            return {
                "width": 1 + (buf[24] | (buf[25] << 8) | (buf[26] << 16)),
                "height": 1 + (buf[27] | (buf[28] << 8) | (buf[29] << 16)),
            }
        if fmt == b"VP8 ":
            return {
                "width": int.from_bytes(buf[26:28], "little") & 0x3FFF,
                "height": int.from_bytes(buf[28:30], "little") & 0x3FFF,
            }
        if fmt == b"VP8L":
            b = int.from_bytes(buf[21:25], "little")
            return {
                "width": (b & 0x3FFF) + 1,
                "height": ((b >> 14) & 0x3FFF) + 1,
            }
    # JPEG：扫 SOFn 段
    if n > 4 and buf[0] == 0xFF and buf[1] == 0xD8:
        i = 2
        while i < n - 9:
            if buf[i] != 0xFF:
                i += 1
                continue
            marker = buf[i + 1]
            if 0xC0 <= marker <= 0xCF and marker not in (0xC4, 0xC8, 0xCC):
                return {
                    "height": int.from_bytes(buf[i + 5 : i + 7], "big"),
                    "width": int.from_bytes(buf[i + 7 : i + 9], "big"),
                }
            i += 2 + int.from_bytes(buf[i + 2 : i + 4], "big")
    return None


async def _download_once(
    image_url: str, *, min_width: int, referer: str
) -> dict[str, Any]:
    try:
        status, headers, buf, final_url = await _bounded_get(
            image_url,
            headers={"Referer": referer or origin_of(image_url)},
            timeout=20.0,
            max_bytes=MAX_IMAGE_BYTES,
        )
    except ScrapeBlocked as e:
        return {"ok": False, "reason": str(e)}
    except httpx.TimeoutException:
        return {"ok": False, "reason": "下载超时"}
    except Exception as e:  # noqa: BLE001 — 与旧版一致，探测失败不抛出
        return {"ok": False, "reason": str(e) or type(e).__name__}

    if status >= 400:
        return {"ok": False, "reason": f"HTTP {status}"}
    ctype = headers.get("content-type", "")
    if not ctype.startswith("image/"):
        return {"ok": False, "reason": f"非图片（{ctype}）"}

    if len(buf) < 8000:
        return {"ok": False, "reason": "文件过小，可能是图标"}

    dim = image_size(buf)
    if dim and dim["width"] < min_width:
        return {"ok": False, "reason": f"宽度仅 {dim['width']}px，低于 {min_width}px"}
    return {
        "ok": True,
        "bytes": len(buf),
        "contentType": ctype,
        "data": buf,
        "finalUrl": final_url,
        **(dim or {}),
    }


def _strip_query(url: str) -> str:
    try:
        parts = urlsplit(url)
    except ValueError:
        return ""
    if not parts.query:
        return ""
    return parts._replace(query="", fragment="").geturl()


async def _download_image(
    image_url: str, *, min_width: int, referer: str = ""
) -> dict[str, Any]:
    res = await _download_once(image_url, min_width=min_width, referer=referer)
    if res.get("ok"):
        return res
    reason = str(res.get("reason") or "")
    # 缩略图参数（如 ?imageMogr2/thumbnail/...、?w=170）导致过小/过窄时，
    # 去掉查询串再试一次，多数 CDN 会返回原图。
    if reason.startswith(("文件过小", "宽度仅")):
        bare = _strip_query(image_url)
        if bare:
            retry = await _download_once(bare, min_width=min_width, referer=referer)
            if retry.get("ok"):
                return retry
    return res


async def probe_image(
    image_url: str, *, min_width: int = 600, referer: str = ""
) -> dict[str, Any]:
    """校验图片可访问且够大，顺带拿到真实体积。"""
    res = await _download_image(image_url, min_width=min_width, referer=referer)
    if not res.get("ok"):
        return res
    dim = {key: res[key] for key in ("width", "height") if key in res}
    return {
        "ok": True,
        "bytes": res["bytes"],
        "contentType": res["contentType"],
        **dim,
    }


async def fetch_image(
    image_url: str, *, min_width: int = 600, referer: str = ""
) -> dict[str, Any]:
    """校验并下载图片，成功时返回原始字节供落盘保存。"""
    res = await _download_image(image_url, min_width=min_width, referer=referer)
    if res.get("ok"):
        res["imageUrl"] = image_url
    return res
