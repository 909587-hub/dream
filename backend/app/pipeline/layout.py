"""第 5 步：排版。

把正文 + 选定配图 + 引用来源合成最终稿：Markdown（可复制）和 HTML（可预览/导出）。
"""

from __future__ import annotations

import re
from typing import Any

THEMES: dict[str, dict[str, str]] = {
    "clean": {
        "label": "简洁白",
        "bg": "#ffffff",
        "fg": "#1a1a1a",
        "accent": "#2563eb",
        "sub": "#6b7280",
    },
    "paper": {
        "label": "纸张米",
        "bg": "#faf7f0",
        "fg": "#2b2520",
        "accent": "#9a6a3a",
        "sub": "#857b6d",
    },
    "night": {
        "label": "夜读黑",
        "bg": "#15171c",
        "fg": "#e6e8ec",
        "accent": "#60a5fa",
        "sub": "#8b93a1",
    },
    "qinglan": {
        "label": "青蓝古金",
        "bg": "#FFFFFF",
        "fg": "#333333",
        "accent": "#287D9C",
        "sub": "#64748B",
        "css": """
  :root{--gold:#B59A68;--line:#DCE8ED;--soft:#F0F7FA;--head:#263746}
  body{background:#EEF0F2;font:16px/1.85 -apple-system,BlinkMacSystemFont,'PingFang SC','Microsoft YaHei',sans-serif}
  .wrap{max-width:677px;background:var(--bg);padding:24px 16px;overflow-wrap:anywhere;counter-reset:fig}
  .hd{margin-bottom:28px}
  h1,h2,h3,h4{color:var(--head)}
  h1{font-size:26px}
  p{margin:0 0 18px;line-height:1.85;letter-spacing:.5px;text-align:left}
  strong{font-weight:700}
  .sub,blockquote{background:var(--soft);border-left:3px solid var(--gold);border-radius:0;
    margin:24px 0;padding:14px 16px;font-size:17px;font-weight:700;line-height:1.7;color:var(--head)}
  .sub{font-size:16px;line-height:1.85;color:var(--ac);font-weight:700}
  .sub:before{content:'“';display:block;color:var(--gold);font:bold 28px/1 sans-serif;margin-bottom:4px}
  nav{margin:28px 0 32px;color:var(--head)}
  nav a{display:flex;align-items:baseline;padding:13px 2px;border-bottom:1px solid var(--line);
    font-size:17px;line-height:1.7;color:inherit}
  nav a:first-of-type{margin-top:4px;border-top:1px solid var(--line)}
  nav b{color:var(--ac);font-size:16px;padding-right:14px}
  h2{margin:32px 0 20px;padding:0 0 14px;border:0;border-bottom:1px solid var(--line);font-size:20px}
  h2[id]{display:grid;grid-template-columns:auto 1fr;align-items:center}
  h2[id]:before{content:attr(data-number);color:var(--gold);font-size:24px;
    border-right:1px solid var(--ac);padding-right:10px;margin-right:14px}
  img,.cover,figure img{max-width:100%;height:auto;border-radius:4px}
  figure{margin:20px 0;counter-increment:fig}
  figcaption{margin-top:8px;color:var(--ac);font-size:12px;text-align:left}
  figcaption:before{content:'图' counter(fig) '｜'}
  .end{display:flex;align-items:center;justify-content:center;gap:14px;margin:36px 0 24px;
    color:var(--ac);font-weight:700;letter-spacing:5px;text-align:center}
  .end:before,.end:after{content:'';width:24%;border-top:1px dashed var(--gold)}
  .refs{background:var(--soft);padding:12px 20px 12px 36px;border-radius:4px}
""",
    },
}


def theme_list() -> list[dict[str, Any]]:
    return [{"key": k, "label": v["label"]} for k, v in THEMES.items()]


_FOLLOW_PARAGRAPHS = (
    "本次的分享到这里就结束了。欢迎 **关注公众号** ，获取更多前沿资料、科技资讯和好玩的实用工具，精彩不错过。",
    "如果你觉得这篇文章有收获的话，欢迎**点赞**👍、**推荐**❤️、**转发**💬 三连，我们下篇见。",
)


_CITATIONS = re.compile(
    r"(`[^`\n]*`|!?\[[^\]\n]*\]\([^\n)]*\))"
    r"|[ \t]*\[\d{1,3}(?:\s*[,，、–-]\s*\d{1,3})*\](?!\()"
)


def run_layout(
    article: dict[str, Any],
    illustrations: dict[str, Any] | None = None,
    research: dict[str, Any] | None = None,
    cover: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> dict[str, Any]:
    options = options or {}
    theme = THEMES.get(options.get("theme") or "") or THEMES["clean"]
    show_credits = options.get("showCredits") is True
    show_sources = options.get("showSources") is True
    qinglan = options.get("theme") == "qinglan"
    show_contents = options.get("showContents") is True
    show_follow = options.get("showFollow") is True
    insert_at = options.get("insertAt") or "after-first-paragraph"

    picked: dict[Any, dict[str, Any]] = {}
    for s in (illustrations or {}).get("sections") or []:
        chosen_id = s.get("chosenId")
        c = next((x for x in (s.get("candidates") or []) if x.get("id") == chosen_id), None)
        if c is not None:
            picked[s.get("sectionId")] = c

    md_parts: list[str] = []
    html_parts: list[str] = []

    # 标题区
    md_parts.append(f"# {article.get('title')}")
    if article.get("subtitle"):
        md_parts.append(f"> {article.get('subtitle')}")

    html_parts.append('<header class="hd">')
    if cover and cover.get("imageUrl"):
        html_parts.append(f'<img class="cover" src="{esc(cover["imageUrl"])}" alt="封面">')
        md_parts.insert(0, f"![封面]({cover['imageUrl']})")
    html_parts.append(f"<h1>{esc(article.get('title'))}</h1>")
    if article.get("subtitle"):
        html_parts.append(f'<p class="sub">{esc(article["subtitle"])}</p>')
    sources = (research or {}).get("sources") or []
    articles_secs = article.get("sections") or []
    html_parts.append("</header>")
    intro = article.get("intro") or ""
    if not show_sources:
        intro = _CITATIONS.sub(r"\1", intro)
    for paragraph in split_blocks(intro):
        md_parts.append(paragraph)
        html_parts.append(block_to_html(paragraph))
    contents: list[str] = []
    contents_at = len(html_parts)

    # 正文 + 配图
    for sec in articles_secs:
        img = picked.get(sec.get("id"))
        section_text = sec.get("markdown") or ""
        if not show_sources:
            section_text = _CITATIONS.sub(r"\1", section_text)
        blocks = split_blocks(section_text)
        fig_md = figure_markdown(img, show_credits) if img else ""
        fig_html = figure_html(img, show_credits) if img else ""

        # 配图插在首段之后，读起来比堆在标题下更自然
        pos = 1 if insert_at == "after-heading" else min(2, len(blocks))

        for i, b in enumerate(blocks):
            if i == pos and fig_md:
                md_parts.append(fig_md)
                html_parts.append(fig_html)
            md_parts.append(b)
            heading = re.match(r"^##[ \t]+(.+)$", b) if qinglan or show_contents else None
            if heading:
                number = f"{len(contents) + 1:02d}"
                title = re.sub(r"^\d+[.、．](?!\d)\s*", "", heading[1]) if qinglan else heading[1]
                label = re.sub(r"!?\[([^]]*)\]\([^)]+\)", r"\1", title)
                contents.append(f'<a href="#sec-{number}"><b>{number}</b>{inline(label)}</a>')
                html_parts.append(
                    f'<h2 id="sec-{number}" data-number="{number}"><span>{inline(title)}</span></h2>'
                )
            else:
                html_parts.append(block_to_html(b))

        # 段落太少时图还没插进去，补在末尾
        if fig_md and len(blocks) <= pos:
            md_parts.append(fig_md)
            html_parts.append(fig_html)

    if show_contents and len(contents) > 1:
        html_parts.insert(contents_at, f"<nav>📌 本文看点{''.join(contents)}</nav>")
    if qinglan and not show_follow:
        html_parts.append('<p class="end">END</p>')

    # 参考资料
    if show_sources and sources:
        used = collect_used_indexes(article, len(sources))
        if used:
            listed = [sources[i] for i in used if 0 <= i < len(sources)]
            listed = [s for s in listed if s]
        else:
            listed = list(sources)

        md_parts.append("## 参考资料")
        html_parts.append('<h2>参考资料</h2><ol class="refs">')
        for n, s in enumerate(listed):
            idx = used[n] if used else n
            md_parts.append(
                f"{n + 1}. [{s.get('title')}]({s.get('url')}) — {s.get('site')}"
                f"{f'，{s.get("date")}' if s.get('date') else ''}"
            )
            html_parts.append(
                f'<li><a href="{esc(s.get("url"))}" target="_blank" rel="noreferrer">'
                f"{esc(s.get('title'))}</a> "
                f'<span class="src">{esc(s.get("site"))}'
                f"{f'，{esc(s.get("date"))}' if s.get('date') else ''}</span> "
                f'<span class="idx">[{idx}]</span></li>'
            )
        html_parts.append("</ol>")

    if show_follow:
        md_parts.extend(_FOLLOW_PARAGRAPHS)
        if qinglan:
            html_parts.append('<p class="end">END</p>')
        html_parts.append('<footer class="follow">')
        html_parts.extend(f"<p>{inline(text)}</p>" for text in _FOLLOW_PARAGRAPHS)
        html_parts.append("</footer>")

    markdown = "\n\n".join(md_parts)
    html = wrap_html("\n".join(html_parts), theme, article.get("title"))

    return {
        "theme": options.get("theme") or "clean",
        "options": {
            "insertAt": insert_at,
            "showCredits": show_credits,
            "showSources": show_sources,
            "showContents": show_contents,
            "showFollow": show_follow,
        },
        "markdown": markdown,
        "html": html,
        "imageCount": len(picked),
        "words": article.get("words"),
    }


def collect_used_indexes(article: dict[str, Any], total: int) -> list[int]:
    used = {
        int(index)
        for index in re.findall(r"\[(\d{1,3})\]", article.get("intro") or "")
        if int(index) < total
    }
    for s in article.get("sections") or []:
        for n in s.get("sourceIndexes") or []:
            if isinstance(n, (int, float)) and 0 <= n < total:
                used.add(int(n))
        for m in re.findall(r"\[(\d{1,3})\]", s.get("markdown") or ""):
            n = int(m)
            if 0 <= n < total:
                used.add(n)
    return sorted(used)


def split_blocks(md: Any) -> list[str]:
    parts = re.split(r"\n{2,}", str(md or ""))
    return [b.strip() for b in parts if b.strip()]


def figure_markdown(img: dict[str, Any], show_credits: bool) -> str:
    cap = img.get("caption") or ""
    credit_obj = img.get("credit") or {}
    credit = credit_obj.get("text") if show_credits and credit_obj.get("text") else ""
    line = " · ".join(x for x in (cap, credit) if x)
    tail = f"\n*{esc_md(line)}*" if line else ""
    return f"![{esc_md(cap)}]({img.get('imageUrl')}){tail}"


def figure_html(img: dict[str, Any], show_credits: bool) -> str:
    cap = img.get("caption") or ""
    credit_obj = img.get("credit") or {}
    credit = credit_obj.get("text") if show_credits and credit_obj.get("text") else ""
    if credit:
        if credit_obj.get("url"):
            credit_html = (
                f' <a class="credit" href="{esc(credit_obj["url"])}" target="_blank" '
                f'rel="noreferrer">{esc(credit)}</a>'
            )
        else:
            credit_html = f' <span class="credit">{esc(credit)}</span>'
    else:
        credit_html = ""
    tag = (
        '<span class="tag gen">AI 示意图</span>'
        if img.get("kind") == "generated"
        else '<span class="tag org">原图</span>'
    )
    if img.get("kind") == "uploaded":
        tag = '<span class="tag org">上传图片</span>'
    return (
        f'<figure><img src="{esc(img.get("imageUrl"))}" alt="{esc(cap)}" loading="lazy">'
        f"<figcaption>{tag}{esc(cap)}{credit_html}</figcaption></figure>"
    )


# 够用的 Markdown→HTML：标题、引用、列表、段落、加粗/斜体/行内码/链接/图片
def block_to_html(block: str) -> str:
    h = re.match(r"^(#{1,4})\s+(.*)$", block)
    if h:
        level = len(h.group(1))
        return f"<h{level}>{inline(h.group(2))}</h{level}>"

    if re.match(r"^>\s?", block):
        body = re.sub(r"^>\s?", "", block, flags=re.MULTILINE)
        return f"<blockquote>{inline(body)}</blockquote>"

    if re.match(r"^(\s*[-*+]\s+)", block):
        items = [line for line in block.split("\n") if re.match(r"^\s*[-*+]\s+", line)]
        lis = "".join(f"<li>{inline(re.sub(r'^\s*[-*+]\s+', '', line))}</li>" for line in items)
        return f"<ul>{lis}</ul>"

    if re.match(r"^\s*\d+\.\s+", block):
        items = [line for line in block.split("\n") if re.match(r"^\s*\d+\.\s+", line)]
        lis = "".join(f"<li>{inline(re.sub(r'^\s*\d+\.\s+', '', line))}</li>" for line in items)
        return f"<ol>{lis}</ol>"

    if re.match(r"^!\[", block):
        return inline(block)

    return f"<p>{inline(block)}</p>"


def inline(text: str) -> str:
    s = esc(text)
    s = re.sub(r"!\[([^\]]*)\]\(([^)]+)\)", r'<img src="\2" alt="\1" loading="lazy">', s)
    s = re.sub(
        r"\[([^\]]+)\]\(([^)]+)\)", r'<a href="\2" target="_blank" rel="noreferrer">\1</a>', s
    )
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(^|[^*])\*([^*\n]+)\*", r"\1<em>\2</em>", s)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    return s.replace("\n", "<br>")


def esc(s: Any) -> str:
    return (
        ("" if s is None else str(s))
        .replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
        .replace('"', "&quot;")
    )


def esc_md(s: Any) -> str:
    return re.sub(r"([\[\]()*_])", r"\\\1", "" if s is None else str(s))


_HTML_TEMPLATE = """<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__</title>
<style>
  :root{--bg:__BG__;--fg:__FG__;--ac:__ACCENT__;--sub:__SUB__}
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--fg);
    font:17px/1.9 "PingFang SC","Hiragino Sans GB","Microsoft YaHei",system-ui,sans-serif;
    -webkit-font-smoothing:antialiased}
  .wrap{max-width:720px;margin:0 auto;padding:48px 20px 96px}
  .hd{margin-bottom:40px}
  .cover{width:100%;border-radius:12px;margin-bottom:28px;display:block}
  h1{font-size:34px;line-height:1.35;margin:0 0 12px;letter-spacing:-.01em}
  .sub{font-size:19px;color:var(--sub);margin:0 0 14px;line-height:1.6}
  h2{font-size:23px;margin:44px 0 16px;padding-left:12px;border-left:4px solid var(--ac);line-height:1.4}
  h3{font-size:19px;margin:32px 0 12px}
  p{margin:0 0 20px;text-align:justify}
  strong{font-weight:600;color:var(--ac)}
  a{color:var(--ac);text-decoration:none;border-bottom:1px solid color-mix(in srgb,var(--ac) 35%,transparent)}
  blockquote{margin:24px 0;padding:14px 18px;border-left:3px solid var(--ac);
    background:color-mix(in srgb,var(--ac) 7%,transparent);border-radius:0 8px 8px 0;color:var(--sub)}
  ul,ol{padding-left:22px;margin:0 0 20px}
  li{margin:8px 0}
  code{background:color-mix(in srgb,var(--sub) 15%,transparent);padding:2px 6px;border-radius:4px;font-size:.9em}
  figure{margin:28px 0}
  figure img{width:100%;border-radius:10px;display:block}
  figcaption{font-size:13px;color:var(--sub);margin-top:10px;line-height:1.6;text-align:center}
  .tag{display:inline-block;font-size:11px;padding:2px 7px;border-radius:4px;margin-right:7px;vertical-align:1px}
  .tag.org{background:color-mix(in srgb,var(--ac) 16%,transparent);color:var(--ac)}
  .tag.gen{background:color-mix(in srgb,var(--sub) 20%,transparent);color:var(--sub)}
  .credit{color:var(--sub);border:0}
  .refs{font-size:14px;color:var(--sub)}
  .refs li{margin:10px 0}
  .refs .src{opacity:.75}
  .refs .idx{opacity:.5;font-size:12px}
  nav a{display:block;padding:8px 0}
  nav b{padding-right:12px}
  .follow{margin:24px 0;padding:22px 20px;border-radius:4px;
    background:var(--soft,color-mix(in srgb,var(--ac) 9%,var(--bg)))}
  .end + .follow{margin-top:0}
  .follow p{margin:0 0 18px;font-size:16px;line-height:1.9;letter-spacing:normal;text-align:left}
  .follow p:last-child{margin:0}
  .follow strong{font-weight:700}
  .follow p:first-child strong{display:inline-block;background:var(--ac);color:var(--bg);
    padding:4px 14px;border-radius:4px}
__THEME_CSS__</style></head>
<body><article class="wrap">
__BODY__
</article></body></html>"""


def wrap_html(body: str, t: dict[str, str], title: Any) -> str:
    return (
        _HTML_TEMPLATE.replace("__THEME_CSS__", t.get("css", ""))
        .replace("__TITLE__", esc(title))
        .replace("__BG__", t["bg"])
        .replace("__FG__", t["fg"])
        .replace("__ACCENT__", t["accent"])
        .replace("__SUB__", t["sub"])
        .replace("__BODY__", body)
    )
