"""网页抓图与校验测试：SSRF 防护、HTML 提取、文件头解析（respx 拦截 HTTP）。"""

from __future__ import annotations

import httpx
import pytest
import respx

from app.providers import scrape
from app.providers.scrape import ScrapeBlocked

PUBLIC_IP = "93.184.216.34"


@pytest.fixture
def public_dns(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scrape, "_resolve_host", lambda host: [PUBLIC_IP])


def png_bytes(width: int, height: int, total: int = 9000) -> bytes:
    head = (
        b"\x89PNG\r\n\x1a\n"
        + (13).to_bytes(4, "big")
        + b"IHDR"
        + width.to_bytes(4, "big")
        + height.to_bytes(4, "big")
        + b"\x08\x06\x00\x00\x00"
    )
    return head + b"\x00" * max(0, total - len(head))


# ---------- 小工具 ----------


def test_looks_like_content_image() -> None:
    assert scrape.looks_like_content_image("https://a.com/photo.jpg") is True
    assert scrape.looks_like_content_image("http://a.com/photo.jpg") is True
    assert scrape.looks_like_content_image("https://a.com/logo.png") is False
    assert scrape.looks_like_content_image("https://a.com/icon/home.png") is False
    assert scrape.looks_like_content_image("https://a.com/pic.svg") is False
    assert scrape.looks_like_content_image("https://a.com/pic.svg?v=1") is False
    assert scrape.looks_like_content_image("https://a.com/photo_60x60.jpg") is False
    assert scrape.looks_like_content_image("https://a.com/photo-100x100.png") is False
    assert scrape.looks_like_content_image("ftp://a.com/photo.jpg") is False
    # 路径段包含 logo/icon 字样但不是整词（moblogo）不应被误判
    assert (
        scrape.looks_like_content_image("https://imagecn.gasgoo.com/moblogo/News/UEditor/1.png")
        is True
    )
    assert scrape.looks_like_content_image("https://a.com/logo/photo.jpg") is False


def test_first_from_srcset() -> None:
    assert scrape.first_from_srcset("a.jpg 400w, b.jpg 1200w, c.jpg 800w") == "b.jpg"
    assert scrape.first_from_srcset("a.jpg, b.jpg") == "a.jpg"
    assert scrape.first_from_srcset("a.jpg 2x, b.jpg 1x") == "a.jpg"
    assert scrape.first_from_srcset("") == ""


def test_absolutize() -> None:
    base = "https://news.example.com/2026/a.html"
    assert scrape.absolutize("/img/x.jpg", base) == "https://news.example.com/img/x.jpg"
    assert scrape.absolutize("x.jpg", base) == "https://news.example.com/2026/x.jpg"
    assert scrape.absolutize("//cdn.example.com/x.jpg", base) == "https://cdn.example.com/x.jpg"
    assert (
        scrape.absolutize("  https://cdn.example.com/x.jpg ", base)
        == "https://cdn.example.com/x.jpg"
    )
    assert scrape.absolutize("data:image/png;base64,xx", base) == ""
    assert scrape.absolutize("", base) == ""


def test_host_and_origin_and_entities() -> None:
    assert scrape.host_of("https://www.example.com:8443/a") == "example.com"
    assert scrape.host_of("not a url") == ""
    assert scrape.origin_of("https://www.example.com:8443/a?b=1") == "https://www.example.com:8443"
    assert scrape.origin_of("nope") == ""
    assert (
        scrape.decode_entities(
            "&quot;a&quot; &#39;b&#039; &apos;c&apos; &nbsp;&ldquo;d&rdquo; &mdash;&lt;e&gt; &amp;amp;"
        )
        == "\"a\" 'b' 'c'  \"d\" —<e> &amp;"
    )
    assert scrape.decode_entities("&#039;x&#39;") == "'x'"


# ---------- SSRF 防护 ----------


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/x",
        "http://10.0.0.1/x",
        "http://172.16.0.1/x",
        "http://192.168.1.1/x",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/x",
        "http://[::1]/x",
        "http://198.18.0.101/x",
    ],
)
def test_assert_public_url_blocks_private_ip(url: str) -> None:
    with pytest.raises(ScrapeBlocked, match="拒绝访问内网地址"):
        scrape.assert_public_url(url)


def test_assert_public_url_allows_fake_ip_proxy_resolution(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # TUN 代理 fake-IP 模式下，公网域名会解析到 198.18.0.0/15
    monkeypatch.setattr(scrape, "_resolve_host", lambda host: ["198.18.0.101"])
    scrape.assert_public_url("https://news.example.com/a")

    # 混入真实内网地址时仍然拦截
    monkeypatch.setattr(scrape, "_resolve_host", lambda host: ["198.18.0.101", "10.0.0.5"])
    with pytest.raises(ScrapeBlocked, match="10.0.0.5"):
        scrape.assert_public_url("https://mixed.example.com/a")


@pytest.mark.parametrize(
    "url", ["ftp://example.com/a", "file:///etc/passwd", "javascript:alert(1)"]
)
def test_assert_public_url_blocks_scheme(url: str) -> None:
    with pytest.raises(ScrapeBlocked, match="不支持的协议"):
        scrape.assert_public_url(url)


def test_assert_public_url_hostname_cases(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scrape, "_resolve_host", lambda host: ["10.0.0.5"])
    with pytest.raises(ScrapeBlocked, match="internal.example.com -> 10.0.0.5"):
        scrape.assert_public_url("http://internal.example.com/a")

    monkeypatch.setattr(scrape, "_resolve_host", lambda host: [PUBLIC_IP, "127.0.0.1"])
    with pytest.raises(ScrapeBlocked, match="127.0.0.1"):
        scrape.assert_public_url("http://mixed.example.com/a")

    def boom(host: str) -> list[str]:
        raise OSError("no dns")

    monkeypatch.setattr(scrape, "_resolve_host", boom)
    with pytest.raises(ScrapeBlocked, match="域名解析失败"):
        scrape.assert_public_url("http://nx.example.com/a")

    monkeypatch.setattr(scrape, "_resolve_host", lambda host: [])
    with pytest.raises(ScrapeBlocked, match="域名解析失败"):
        scrape.assert_public_url("http://empty.example.com/a")

    monkeypatch.setattr(scrape, "_resolve_host", lambda host: [PUBLIC_IP])
    scrape.assert_public_url("https://public.example.com/a")
    scrape.assert_public_url("https://8.8.8.8/a")


# ---------- HTML 提取 ----------


HTML_PAGE = """<!doctype html>
<html><head>
<title>页面标题</title>
<meta property="og:title" content="OG 标题 &amp; 副题">
<meta property="og:site_name" content="示例网">
<meta property="og:image" content="https://cdn.example.com/og.jpg">
<meta name="twitter:image" content="/images/tw.jpg">
</head><body>
<figure><img src="https://cdn.example.com/fig-1.jpg" alt="fig"><figcaption>图注 &quot;一&quot;</figcaption></figure>
<figure><img data-src="https://cdn.example.com/fig-2.jpg"></figure>
<img src="https://cdn.example.com/logo.png" alt="logo">
<img src="/images/photo_60x60.jpg">
<img srcset="https://cdn.example.com/small.jpg 400w, https://cdn.example.com/big.jpg 1200w" alt="大图">
<img src="data:image/png;base64,xxx">
<img src="https://cdn.example.com/og.jpg" alt="重复">
</body></html>"""


def test_parse_images_dedupes_prioritizes_and_filters() -> None:
    final = "https://news.example.com/2026/a.html"
    imgs = scrape.parse_images(HTML_PAGE, final)
    assert [im["imageUrl"] for im in imgs] == [
        "https://cdn.example.com/og.jpg",
        "https://news.example.com/images/tw.jpg",
        "https://cdn.example.com/fig-1.jpg",
        "https://cdn.example.com/fig-2.jpg",
        "https://cdn.example.com/big.jpg",
    ]
    assert all("score" not in im for im in imgs)
    first = imgs[0]
    assert first["pageUrl"] == final
    assert first["pageTitle"] == "OG 标题 & 副题"
    assert first["siteName"] == "示例网"
    assert first["caption"] == "OG 标题 & 副题"
    assert imgs[2]["caption"] == '图注 "一"'
    assert imgs[3]["caption"] == ""
    assert imgs[4]["caption"] == "大图"
    assert len(scrape.parse_images(HTML_PAGE, final, limit=2)) == 2


def test_parse_images_fallbacks() -> None:
    html = (
        '<html><head><title>只有标题</title></head><body><img src="/a.jpg" alt="A"></body></html>'
    )
    imgs = scrape.parse_images(html, "https://www.site.com/p/1")
    assert len(imgs) == 1
    assert imgs[0]["pageTitle"] == "只有标题"
    assert imgs[0]["siteName"] == "site.com"
    assert imgs[0]["imageUrl"] == "https://www.site.com/a.jpg"
    assert imgs[0]["caption"] == "A"
    assert "score" not in imgs[0]


@respx.mock
async def test_extract_images_follows_redirect(public_dns: None) -> None:
    respx.get("https://news.example.com/a").mock(
        return_value=httpx.Response(302, headers={"location": "https://news.example.com/final"})
    )
    respx.get("https://news.example.com/final").mock(
        return_value=httpx.Response(
            200, text=HTML_PAGE, headers={"content-type": "text/html; charset=utf-8"}
        )
    )
    imgs = await scrape.extract_images("https://news.example.com/a", limit=8)
    assert len(imgs) == 5
    assert all(im["pageUrl"] == "https://news.example.com/final" for im in imgs)


@respx.mock
async def test_extract_images_failures_return_empty(public_dns: None) -> None:
    respx.get("https://news.example.com/500").mock(
        return_value=httpx.Response(500, text="err", headers={"content-type": "text/html"})
    )
    assert await scrape.extract_images("https://news.example.com/500") == []

    respx.get("https://news.example.com/json").mock(return_value=httpx.Response(200, json={}))
    assert await scrape.extract_images("https://news.example.com/json") == []

    # 重定向到内网地址 → 逐跳校验拦截
    respx.get("https://news.example.com/evil").mock(
        return_value=httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
    )
    secret = respx.get("http://127.0.0.1/secret").mock(return_value=httpx.Response(200, text="x"))
    assert await scrape.extract_images("https://news.example.com/evil") == []
    assert not secret.called


# ---------- 图片探测 ----------


@respx.mock
async def test_probe_image_ok_and_rejects(public_dns: None) -> None:
    url = "https://cdn.example.com/a.png"
    respx.get(url).mock(
        return_value=httpx.Response(
            200, content=png_bytes(1280, 720), headers={"content-type": "image/png"}
        )
    )
    probe = await scrape.probe_image(url)
    assert probe == {
        "ok": True,
        "bytes": 9000,
        "contentType": "image/png",
        "width": 1280,
        "height": 720,
    }
    req = respx.calls.last.request
    assert req.headers["referer"] == "https://cdn.example.com"

    wide = "https://cdn.example.com/small-width.png"
    respx.get(wide).mock(
        return_value=httpx.Response(
            200, content=png_bytes(400, 300), headers={"content-type": "image/png"}
        )
    )
    assert (await scrape.probe_image(wide))["reason"] == "宽度仅 400px，低于 600px"
    assert (await scrape.probe_image(wide, min_width=300))["ok"] is True

    tiny = "https://cdn.example.com/tiny.png"
    respx.get(tiny).mock(
        return_value=httpx.Response(
            200, content=png_bytes(1280, 720, total=100), headers={"content-type": "image/png"}
        )
    )
    assert (await scrape.probe_image(tiny)) == {"ok": False, "reason": "文件过小，可能是图标"}

    html = "https://cdn.example.com/page"
    respx.get(html).mock(
        return_value=httpx.Response(200, text="hi", headers={"content-type": "text/html"})
    )
    assert (await scrape.probe_image(html)) == {"ok": False, "reason": "非图片（text/html）"}

    missing = "https://cdn.example.com/404.png"
    respx.get(missing).mock(return_value=httpx.Response(404, text="nope"))
    assert (await scrape.probe_image(missing)) == {"ok": False, "reason": "HTTP 404"}


@respx.mock
async def test_probe_image_timeout_and_private_host(public_dns: None) -> None:
    url = "https://cdn.example.com/slow.png"
    respx.get(url).mock(side_effect=httpx.ReadTimeout("slow"))
    assert (await scrape.probe_image(url)) == {"ok": False, "reason": "下载超时"}

    assert await scrape.probe_image("http://192.168.1.10/a.jpg") == {
        "ok": False,
        "reason": "拒绝访问内网地址：192.168.1.10",
    }


@respx.mock
async def test_fetch_image_returns_bytes(public_dns: None) -> None:
    url = "https://cdn.example.com/a.png"
    data = png_bytes(1280, 720)
    respx.get(url).mock(
        return_value=httpx.Response(200, content=data, headers={"content-type": "image/png"})
    )
    res = await scrape.fetch_image(url)
    assert res["ok"] is True
    assert res["data"] == data
    assert res["imageUrl"] == url
    assert res["finalUrl"] == url
    assert res["bytes"] == len(data)
    assert res["width"] == 1280
    assert res["height"] == 720

    bad = "https://cdn.example.com/small.png"
    respx.get(bad).mock(
        return_value=httpx.Response(
            200, content=png_bytes(300, 200), headers={"content-type": "image/png"}
        )
    )
    assert (await scrape.fetch_image(bad))["ok"] is False


def test_parse_images_container_lazy_and_background() -> None:
    html = """<html><head><title>T</title></head><body>
<div class="commonContainer" data-original="https://cdn.example.com/lazy-body.jpg"></div>
<div class="thumb" data-src="/images/thumb.jpg" style="background-image:url('/images/bg.jpg')"></div>
<a data-url="https://news.example.com/other.html">链接</a>
<div data-original="https://news.example.com/not-image.html"></div>
<div style="background: url(https://cdn.example.com/bg2.png)"></div>
</body></html>"""
    imgs = scrape.parse_images(html, "https://news.example.com/a.html")
    assert [im["imageUrl"] for im in imgs] == [
        "https://cdn.example.com/lazy-body.jpg",
        "https://news.example.com/images/thumb.jpg",
        "https://news.example.com/images/bg.jpg",
        "https://cdn.example.com/bg2.png",
    ]


@respx.mock
async def test_probe_image_retries_without_resize_query(public_dns: None) -> None:
    thumb = "https://cdn.example.com/pic.jpg?imageMogr2/thumbnail/!170x100r/gr"
    respx.get(thumb).mock(
        return_value=httpx.Response(
            200, content=png_bytes(170, 100, total=100), headers={"content-type": "image/png"}
        )
    )
    full = "https://cdn.example.com/pic.jpg"
    respx.get(full).mock(
        return_value=httpx.Response(
            200, content=png_bytes(1280, 720), headers={"content-type": "image/png"}
        )
    )
    probe = await scrape.probe_image(thumb, min_width=480)
    assert probe["ok"] is True
    assert probe["width"] == 1280

    # 去掉查询参数后仍失败 → 返回原始拒绝原因
    bad = "https://cdn.example.com/narrow.png?w=170"
    respx.get(bad).mock(
        return_value=httpx.Response(
            200, content=png_bytes(170, 100, total=9000), headers={"content-type": "image/png"}
        )
    )
    respx.get("https://cdn.example.com/narrow.png").mock(
        return_value=httpx.Response(
            200, content=png_bytes(200, 100, total=9000), headers={"content-type": "image/png"}
        )
    )
    res = await scrape.probe_image(bad, min_width=480)
    assert res["ok"] is False
    assert res["reason"].startswith("宽度仅")


@respx.mock
async def test_probe_image_uses_page_referer(public_dns: None) -> None:
    url = "https://cdn.example.com/a.png"
    respx.get(url).mock(
        return_value=httpx.Response(
            200, content=png_bytes(1280, 720), headers={"content-type": "image/png"}
        )
    )
    await scrape.probe_image(url, referer="https://news.example.com/a.html")
    assert respx.calls.last.request.headers["referer"] == "https://news.example.com/a.html"


# ---------- 网页正文提取 ----------

ARTICLE_PAGE = """<!doctype html>
<html><head>
<title>页面标题</title>
<meta property="og:title" content="文章标题 &amp; 副题">
<meta property="og:site_name" content="示例网">
<meta property="og:image" content="https://cdn.example.com/og.jpg">
</head><body>
<header><nav>首页 关于我们</nav></header>
<article>
<h1>文章标题</h1>
<p>第一段正文，包含关键事实。</p>
<p>第二段正文，<strong>加粗部分</strong>也会保留。</p>
<script>var x = 1;</script>
<figure><img src="https://cdn.example.com/fig.jpg" alt="图"><figcaption>图注</figcaption></figure>
<blockquote><p>引用的一段话</p></blockquote>
<p>第一段正文，包含关键事实。</p>
</article>
<footer>版权所有</footer>
</body></html>"""


def test_parse_page_extracts_clean_text_and_images() -> None:
    final = "https://news.example.com/2026/a.html"
    page = scrape.parse_page(ARTICLE_PAGE, final)
    assert page["title"] == "文章标题 & 副题"
    assert page["siteName"] == "示例网"
    assert page["url"] == final
    assert page["truncated"] is False
    assert page["text"] == (
        "文章标题\n\n第一段正文，包含关键事实。\n\n第二段正文， 加粗部分 也会保留。\n\n引用的一段话"
    )
    assert page["textLength"] == len(page["text"])
    assert "首页" not in page["text"]
    assert "版权所有" not in page["text"]
    assert "var x" not in page["text"]
    assert [im["imageUrl"] for im in page["images"]] == [
        "https://cdn.example.com/og.jpg",
        "https://cdn.example.com/fig.jpg",
    ]
    one = scrape.parse_page(ARTICLE_PAGE, final, image_limit=1)
    assert [im["imageUrl"] for im in one["images"]] == ["https://cdn.example.com/og.jpg"]


def test_parse_page_falls_back_to_paragraph_div_and_truncates(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    html = (
        "<html><head><title>T</title></head><body>"
        "<div><p>段落一</p><p>段落二</p></div>"
        "<div><p>主内容一</p><p>主内容二</p><p>主内容三</p></div>"
        "</body></html>"
    )
    page = scrape.parse_page(html, "https://www.site.com/p/1")
    assert page["title"] == "T"
    assert page["siteName"] == "site.com"
    assert page["text"] == "主内容一\n\n主内容二\n\n主内容三"

    monkeypatch.setattr(scrape, "MAX_PAGE_TEXT", 10)
    small = scrape.parse_page(html, "https://www.site.com/p/1")
    assert small["truncated"] is True
    assert small["text"] == "主内容一\n\n主内容二"
    assert small["textLength"] == len("主内容一\n\n主内容二\n\n主内容三")


NOISY_ARTICLE_PAGE = """<!doctype html>
<html><head><title>有噪声的文章</title></head><body>
<main>
<article class="markdown-body">
<blockquote class="sr-only"><h2>Documentation Index</h2><p>Fetch the complete documentation index at: /llms.txt</p></blockquote>
<h1>有噪声的文章</h1>
<p>第一段正文，交代事情经过。</p>
<p>第二段正文，给出具体数字和细节。</p>
<h2>相关推荐</h2>
<ul>
<li>另一篇文章：完全无关的推荐标题</li>
<li>再一篇文章：另一个推荐标题</li>
</ul>
</article>
<div class="feedback-toolbar"><p>Was this page helpful?</p></div>
<section id="news-related-sec"><h2>相关资讯</h2><p>页尾相关资讯列表项</p></section>
</main>
</body></html>"""


def test_parse_page_strips_boilerplate_lines_and_related_tail() -> None:
    page = scrape.parse_page(NOISY_ARTICLE_PAGE, "https://docs.example.com/glm")
    assert page["text"] == (
        "有噪声的文章\n\n第一段正文，交代事情经过。\n\n第二段正文，给出具体数字和细节。"
    )


def test_parse_page_drops_footer_community_and_legal_lines() -> None:
    html = """<html><head><title>T</title></head><body><article>
<p>这是真正的正文段落，讲了产品发布的时间和参数。</p>
<p>这是第二段正文，讲了价格和开放范围。</p>
<p>加入社群</p>
<p>微信群</p>
<p>扫码加入开发者交流群</p>
<p>编辑：罗浩</p>
<p>声明：本文内容不构成投资建议，据此操作风险自担。</p>
<p>Copyright © 2013 - 2026 Tencent Cloud. All Rights Reserved.</p>
<p>Was this page helpful?</p>
<p>相关阅读</p>
<p>某篇无关旧文</p>
</article></body></html>"""
    page = scrape.parse_page(html, "https://news.example.com/a")
    assert page["text"] == (
        "这是真正的正文段落，讲了产品发布的时间和参数。\n\n这是第二段正文，讲了价格和开放范围。"
    )


def test_parse_page_keeps_related_heading_with_real_content_after_it() -> None:
    html = """<html><body><article>
<p>开头段落，说明为什么值得关注这件事。</p>
<h2>相关背景</h2>
<p>这一段是正文的延续，解释相关背景，并不是推荐链接列表。</p>
<p>这一段继续展开，讲清楚对普通读者的影响。</p>
<p>结尾段落，给出作者的判断和结论。</p>
</article></body></html>"""
    text = scrape.parse_page(html, "https://news.example.com/a")["text"]
    assert "相关背景" in text
    assert "结尾段落" in text


def test_parse_page_cleans_page_without_block_tags() -> None:
    html = """<html><body><div class="blob">
<table><tbody>
<tr><td><span>GLM</span><span>-5.4</span> <span>License</span></td></tr>
<tr><td>Permission <span class="hljs-keyword">is</span> hereby granted, free of charge, to any person obtaining a copy.</td></tr>
<tr><td>第二行：若被许可方在任意连续</td></tr>
<tr><td>12 个月内累计总收入超过 10 亿美元，须通过安全审查。</td></tr>
</tbody></table>
</div></body></html>"""
    page = scrape.parse_page(html, "https://models.example.com/blob/LICENSE")
    lines = page["text"].split("\n\n")
    assert "GLM -5.4 License" in lines
    assert any(line.startswith("Permission is hereby granted") for line in lines)
    assert not any(line.strip() in {"GLM", "-5.4", "is", "12"} for line in lines)


def test_parse_page_drops_nav_only_page() -> None:
    html = """<html><body><div>
<div><a href="#">Terms</a></div><div><a href="#">Privacy</a></div>
<div><a href="#">More</a></div><div><a href="#">About</a></div>
<div><a href="#">Press</a></div><div><a href="#">Copyright</a></div>
<div><a href="#">Contact us</a></div><div><a href="#">Creators</a></div>
</div></body></html>"""
    page = scrape.parse_page(html, "https://video.example.com/watch?v=1")
    assert page["text"] == ""
    assert page["textLength"] == 0


def test_parse_page_keeps_title_inside_article_header() -> None:
    html = """<html><body><article>
<div class="article-header"><h1>文章标题</h1></div>
<p>正文第一段，包含主要内容。</p>
<section class="article-download-cta"><p>下一步</p><h2>下载客户端</h2></section>
</article></body></html>"""
    text = scrape.parse_page(html, "https://news.example.com/a")["text"]
    assert text == "文章标题\n\n正文第一段，包含主要内容。"


def test_parse_page_does_not_prune_wrapper_holding_the_article() -> None:
    body = "<p>正文段落一，包含事件的完整经过。</p><p>正文段落二，继续补充细节。</p>"
    html = f'<html><body><div class="sidebar-layout">{body}</div></body></html>'
    text = scrape.parse_page(html, "https://news.example.com/a")["text"]
    assert "正文段落一" in text
    assert "正文段落二" in text


@respx.mock
async def test_fetch_page_ok_and_failures(public_dns: None) -> None:
    respx.get("https://news.example.com/a").mock(
        return_value=httpx.Response(
            200, text=ARTICLE_PAGE, headers={"content-type": "text/html; charset=utf-8"}
        )
    )
    res = await scrape.fetch_page("https://news.example.com/a", image_limit=1)
    assert res["ok"] is True
    assert res["url"] == "https://news.example.com/a"
    assert "第一段正文" in res["text"]
    assert len(res["images"]) == 1

    respx.get("https://news.example.com/403").mock(
        return_value=httpx.Response(403, text="no", headers={"content-type": "text/html"})
    )
    assert await scrape.fetch_page("https://news.example.com/403") == {
        "ok": False,
        "reason": "HTTP 403",
    }

    respx.get("https://news.example.com/json").mock(return_value=httpx.Response(200, json={}))
    blocked = await scrape.fetch_page("https://news.example.com/json")
    assert blocked["ok"] is False
    assert "非 HTML 页面" in blocked["reason"]

    respx.get("https://news.example.com/evil").mock(
        return_value=httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})
    )
    secret = respx.get("http://127.0.0.1/secret").mock(return_value=httpx.Response(200, text="x"))
    evil = await scrape.fetch_page("https://news.example.com/evil")
    assert evil["ok"] is False
    assert "拒绝访问内网地址" in evil["reason"]
    assert not secret.called


def test_parse_images_placeholder_alt_url() -> None:
    html = """<html><head><title>T</title></head><body>
<img alt="https://www2.autoimg.cn/chejiahaodfs/g31/M0B/B7/F3/autohomecar__abc.jpg"
 class="auto-react-image-placeholder" src="data:image/gif;base64,R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7"/>
<img alt="//cdn.example.com/from-title.png" title="//cdn.example.com/from-title.png"/>
<img src="data:image/gif;base64,xx" alt="普通说明文字，不是图片地址">
<img alt="https://news.example.com/other.html" src="data:image/gif;base64,xx">
</body></html>"""
    imgs = scrape.parse_images(html, "https://news.example.com/a.html")
    assert [im["imageUrl"] for im in imgs] == [
        "https://www2.autoimg.cn/chejiahaodfs/g31/M0B/B7/F3/autohomecar__abc.jpg",
        "https://cdn.example.com/from-title.png",
    ]
    assert imgs[0]["caption"] == (
        "https://www2.autoimg.cn/chejiahaodfs/g31/M0B/B7/F3/autohomecar__abc.jpg"
    )


def test_parse_images_from_script_json() -> None:
    html = """<html><head><title>T</title></head><body>
<script>window.__DATA__ = {"content":"<p>x</p><img src=\\"https:\\/\\/cdn.example.com\\/editor-1.jpg\\">",
"more":"//cdn.example.com/editor-2.png?x_image_process=text/abc"};</script>
<script>var loader = "https://cdn.example.com/app.js";</script>
<script src="https://cdn.example.com/lib.js"></script>
</body></html>"""
    imgs = scrape.parse_images(html, "https://news.example.com/a.html")
    assert [im["imageUrl"] for im in imgs] == [
        "https://cdn.example.com/editor-1.jpg",
        "https://cdn.example.com/editor-2.png?x_image_process=text/abc",
    ]
