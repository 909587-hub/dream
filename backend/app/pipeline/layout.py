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

_CITE_RUN = re.compile(r"[ \t]*(?:\[\d{1,3}\][ \t]*)+(?!\()")


def _source_label(source: dict[str, Any] | None) -> str:
    if not isinstance(source, dict):
        return "资料"
    return str(source.get("site") or source.get("title") or "资料").strip() or "资料"


def readable_citations(text: str, sources: list[dict[str, Any]]) -> str:
    """把正文里的 [n] 标注换成公众号里读得通顺的来源说明，避免读者看到裸编号。"""
    def repl(m: re.Match[str]) -> str:
        labels: list[str] = []
        for raw in re.findall(r"\[(\d{1,3})\]", m.group(0)):
            idx = int(raw)
            if 0 <= idx < len(sources):
                label = _source_label(sources[idx])
                if label not in labels:
                    labels.append(label)
        if not labels:
            return ""
        return f"（据 {'、'.join(labels)}）"

    parts = re.split(r"(`[^`\n]*`|!?\[[^\]\n]*\]\([^\n)]*\))", text)
    for i, part in enumerate(parts):
        if i % 2 == 0:
            parts[i] = _CITE_RUN.sub(repl, part)
    return "".join(parts)


def primary_link_sources(research: dict[str, Any] | None) -> list[dict[str, Any]]:
    """资料包抽取出的官方公告/GitHub/Hugging Face 等一手链接，作为参考资料补充。"""
    digest = (research or {}).get("digest") or {}
    links: list[dict[str, Any]] = []
    seen: set[str] = set()
    for source in (research or {}).get("sources") or []:
        if isinstance(source, dict) and source.get("url"):
            seen.add(str(source["url"]).strip())
    for link in digest.get("primaryLinks") or []:
        if not isinstance(link, dict):
            continue
        url = str(link.get("url") or "").strip()
        if not url or url in seen:
            continue
        seen.add(url)
        links.append(
            {
                "title": str(link.get("label") or url).strip(),
                "url": url,
                "site": "一手来源",
                "date": "",
            }
        )
    return links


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
    if show_sources:
        intro = readable_citations(intro, sources)
    else:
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
        if show_sources:
            section_text = readable_citations(section_text, sources)
        else:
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
    links = primary_link_sources(research) if show_sources else []
    if show_sources and (sources or links):
        used = collect_used_indexes(article, len(sources))
        if used:
            listed = [sources[i] for i in used if 0 <= i < len(sources)]
            listed = [s for s in listed if s]
        else:
            listed = list(sources)
        listed = listed + links

        md_parts.append("## 参考资料")
        html_parts.append('<h2>参考资料</h2><ol class="refs">')
        for n, s in enumerate(listed):
            md_parts.append(
                f"{n + 1}. [{s.get('title')}]({s.get('url')}) — {s.get('site')}"
                f"{f'，{s.get('date')}' if s.get('date') else ''}"
            )
            html_parts.append(
                f'<li><a href="{esc(s.get("url"))}" target="_blank" rel="noreferrer">'
                f"{esc(s.get('title'))}</a> "
                f'<span class="src">{esc(s.get("site"))}'
                f"{f'，{esc(s.get("date"))}' if s.get('date') else ''}</span></li>"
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



# ---------- 公众号兼容输出 ----------
# 公众号编辑器会丢掉 <style>、class、CSS 变量、flex/grid、伪元素和 color-mix，
# 因此这里生成一套完全内联样式的 HTML，粘贴后保持原有排版。

_WX_THEMES: dict[str, dict[str, str]] = {
    "clean": {
        "bg": "#ffffff", "fg": "#1a1a1a", "accent": "#2563eb", "sub": "#6b7280",
        "head": "#1a1a1a", "gold": "#2563eb", "line": "#e5e7eb", "soft": "#f1f5fd",
    },
    "paper": {
        "bg": "#faf7f0", "fg": "#2b2520", "accent": "#9a6a3a", "sub": "#857b6d",
        "head": "#2b2520", "gold": "#9a6a3a", "line": "#e6ddcf", "soft": "#f2ebe0",
    },
    "night": {
        "bg": "#15171c", "fg": "#e6e8ec", "accent": "#60a5fa", "sub": "#8b93a1",
        "head": "#e6e8ec", "gold": "#60a5fa", "line": "#2b303a", "soft": "#1f242d",
    },
    "qinglan": {
        "bg": "#FFFFFF", "fg": "#333333", "accent": "#287D9C", "sub": "#64748B",
        "head": "#263746", "gold": "#B59A68", "line": "#DCE8ED", "soft": "#F0F7FA",
    },
}


def _wx_styles(theme_key: str) -> dict[str, str]:
    t = _WX_THEMES.get(theme_key) or _WX_THEMES["clean"]
    qinglan = theme_key == "qinglan"
    accent = t["accent"]
    base = {
        "wrap": (
            f"font-size:16px;line-height:1.85;color:{t['fg']};background-color:{t['bg']};"
            "padding:24px 16px;letter-spacing:0.5px;word-break:break-word;"
            if qinglan
            else f"font-size:16px;line-height:1.85;color:{t['fg']};background-color:{t['bg']};"
            "padding:8px 4px;word-break:break-word;"
        ),
        "h1": (
            f"margin:0 0 12px;font-size:26px;line-height:1.35;font-weight:700;color:{t['head']};"
            if qinglan
            else f"margin:0 0 12px;font-size:28px;line-height:1.35;font-weight:700;color:{t['head']};"
        ),
        "h2": (
            f"margin:32px 0 20px;padding:0 0 14px;font-size:20px;line-height:1.5;"
            f"font-weight:700;color:{t['head']};border-bottom:1px solid {t['line']};"
            if qinglan
            else f"margin:44px 0 16px;padding-left:12px;border-left:4px solid {accent};"
            f"font-size:22px;line-height:1.4;font-weight:700;color:{t['fg']};"
        ),
        "h3": (
            f"margin:32px 0 12px;font-size:19px;line-height:1.5;font-weight:700;color:{t['head']};"
            if qinglan
            else f"margin:32px 0 12px;font-size:19px;line-height:1.5;font-weight:700;color:{t['fg']};"
        ),
        "h4": f"margin:24px 0 10px;font-size:17px;line-height:1.5;font-weight:700;color:{t['head']};",
        "p": (
            f"margin:0 0 18px;line-height:1.85;font-size:16px;color:{t['fg']};"
            "letter-spacing:0.5px;text-align:left;"
            if qinglan
            else f"margin:0 0 20px;line-height:1.9;font-size:16px;color:{t['fg']};text-align:justify;"
        ),
        "sub": (
            f"margin:24px 0;padding:14px 16px;background-color:{t['soft']};"
            f"border-left:3px solid {t['gold']};font-size:16px;line-height:1.85;"
            f"font-weight:700;color:{accent};"
            if qinglan
            else f"margin:0 0 18px;font-size:17px;line-height:1.6;color:{t['sub']};"
        ),
        "sub_quote": (
            f"display:block;color:{t['gold']};font-size:28px;line-height:1;"
            "font-weight:700;margin-bottom:4px;"
        ),
        "blockquote": (
            f"margin:24px 0;padding:14px 16px;border-left:3px solid {t['gold']};"
            f"background-color:{t['soft']};font-size:17px;line-height:1.7;"
            f"font-weight:700;color:{t['head']};"
            if qinglan
            else f"margin:24px 0;padding:14px 18px;border-left:3px solid {accent};"
            f"background-color:{t['soft']};border-radius:0 8px 8px 0;"
            f"font-size:15px;line-height:1.75;color:{t['sub']};"
        ),
        "strong": (
            f"font-weight:700;color:{t['head']};"
            if qinglan
            else f"font-weight:600;color:{accent};"
        ),
        "em": "font-style:italic;",
        "code": f"padding:2px 6px;border-radius:4px;background-color:{t['soft']};font-size:14px;color:{t['head']};",
        "link": f"color:{accent};text-decoration:none;border-bottom:1px solid {accent};",
        "ul": "margin:0 0 20px;padding-left:22px;",
        "ol": "margin:0 0 20px;padding-left:22px;",
        "li": f"margin:8px 0;line-height:1.85;color:{t['fg']};",
        "img": "max-width:100%;height:auto;display:block;margin:20px 0;border-radius:10px;",
        "figure": "margin:20px 0;" if qinglan else "margin:28px 0;",
        "figimg": (
            "width:100%;height:auto;display:block;border-radius:4px;"
            if qinglan
            else "width:100%;height:auto;display:block;border-radius:10px;"
        ),
        "figcap": (
            f"margin:8px 0 0;font-size:12px;line-height:1.6;color:{accent};text-align:left;"
            if qinglan
            else f"margin:10px 0 0;font-size:13px;line-height:1.6;color:{t['sub']};text-align:center;"
        ),
        "fig_no": f"color:{accent};",
        "tag_org": (
            "display:inline-block;font-size:11px;line-height:1.6;padding:2px 7px;"
            f"border-radius:4px;margin-right:7px;background-color:{t['soft']};color:{accent};"
        ),
        "tag_gen": (
            "display:inline-block;font-size:11px;line-height:1.6;padding:2px 7px;"
            f"border-radius:4px;margin-right:7px;background-color:{t['soft']};color:{t['sub']};"
        ),
        "credit": f"color:{t['sub']};font-size:12px;",
        "cover": (
            "width:100%;height:auto;display:block;border-radius:4px;margin:0 0 24px;"
            if qinglan
            else "width:100%;height:auto;display:block;border-radius:12px;margin:0 0 28px;"
        ),
        "refs": (
            f"margin:8px 0 16px;padding:12px 20px 12px 36px;background-color:{t['soft']};"
            f"border-radius:4px;font-size:14px;line-height:1.7;color:{t['sub']};"
            if qinglan
            else f"margin:8px 0 16px;padding-left:22px;font-size:14px;line-height:1.7;color:{t['sub']};"
        ),
        "refs_li": "margin:10px 0;",
        "refs_src": f"color:{t['sub']};",
        "refs_idx": f"font-size:12px;color:{t['sub']};",
        "nav": (
            f"margin:28px 0 32px;color:{t['head']};"
            if qinglan
            else f"margin:28px 0 32px;color:{t['head']};"
        ),
        "nav_title": f"margin:0 0 6px;font-size:15px;line-height:1.7;font-weight:700;color:{t['head']};",
        "nav_item": (
            f"margin:0;padding:13px 2px;border-bottom:1px solid {t['line']};"
            f"font-size:17px;line-height:1.7;color:{t['head']};"
            if qinglan
            else f"margin:0;padding:8px 0;font-size:15px;line-height:1.7;color:{t['head']};"
        ),
        "nav_item_first": (
            f"margin:4px 0 0;padding:13px 2px;border-top:1px solid {t['line']};"
            f"border-bottom:1px solid {t['line']};font-size:17px;line-height:1.7;color:{t['head']};"
        ),
        "nav_num": (
            f"color:{accent};font-size:16px;font-weight:700;padding-right:14px;"
            if qinglan
            else f"color:{accent};font-weight:700;padding-right:12px;"
        ),
        "end": (
            f"margin:36px 0 24px;text-align:center;font-size:16px;font-weight:700;"
            f"letter-spacing:5px;color:{accent};"
        ),
        "end_line": f"display:inline-block;width:24%;border-top:1px dashed {t['gold']};vertical-align:middle;",
        "end_text": "display:inline-block;padding:0 14px;vertical-align:middle;",
        "follow": (
            f"margin:0 0 24px;padding:22px 20px;background-color:{t['soft']};border-radius:4px;"
            if qinglan
            else f"margin:24px 0;padding:22px 20px;background-color:{t['soft']};border-radius:4px;"
        ),
        "follow_p": f"margin:0 0 18px;font-size:16px;line-height:1.9;color:{t['head']};text-align:left;",
        "follow_p_last": f"margin:0;font-size:16px;line-height:1.9;color:{t['head']};text-align:left;",
        "follow_badge": (
            f"display:inline-block;background-color:{accent};color:{t['bg']};"
            "padding:4px 14px;border-radius:4px;font-weight:700;"
        ),
    }
    return base


def _wx_end(st: dict[str, str]) -> str:
    return (
        f'<section style="{st["end"]}">'
        f'<span style="{st["end_line"]}"></span>'
        f'<span style="{st["end_text"]}">END</span>'
        f'<span style="{st["end_line"]}"></span>'
        "</section>"
    )


def _wx_inline(text: str, st: dict[str, str]) -> str:
    s = inline(text)
    s = s.replace("<strong>", f'<strong style="{st["strong"]}">')
    s = s.replace("<em>", f'<em style="{st["em"]}">')
    s = s.replace("<code>", f'<code style="{st["code"]}">')
    s = s.replace("<a ", f'<a style="{st["link"]}" ')
    s = re.sub(r"<img ", f'<img style="{st["img"]}" ', s)
    return s


def _wx_block(block: str, st: dict[str, str]) -> str:
    h = re.match(r"^(#{1,4})\s+(.*)$", block)
    if h:
        level = len(h.group(1))
        style = st.get(f"h{level}", st["h4"])
        # 公众号编辑器会丢弃 h1~h6 标签，用 section 包裹才能保留标题文字和样式
        return f'<section style="{style}">{_wx_inline(h.group(2), st)}</section>'
    if re.match(r"^>\s?", block):
        body = re.sub(r"^>\s?", "", block, flags=re.MULTILINE)
        return f'<blockquote style="{st["blockquote"]}">{_wx_inline(body, st)}</blockquote>'
    if re.match(r"^(\s*[-*+]\s+)", block):
        items = [line for line in block.split("\n") if re.match(r"^\s*[-*+]\s+", line)]
        lis = "".join(
            f'<li style="{st["li"]}">{_wx_inline(re.sub(r"^\s*[-*+]\s+", "", line), st)}</li>'
            for line in items
        )
        return f'<ul style="{st["ul"]}">{lis}</ul>'
    if re.match(r"^\s*\d+\.\s+", block):
        items = [line for line in block.split("\n") if re.match(r"^\s*\d+\.\s+", line)]
        lis = "".join(
            f'<li style="{st["li"]}">{_wx_inline(re.sub(r"^\s*\d+\.\s+", "", line), st)}</li>'
            for line in items
        )
        return f'<ol style="{st["ol"]}">{lis}</ol>'
    if re.match(r"^!\[", block):
        return _wx_inline(block, st)
    return f'<p style="{st["p"]}">{_wx_inline(block, st)}</p>'


def _wx_figure(
    img: dict[str, Any],
    show_credits: bool,
    st: dict[str, str],
    figure_no: int | None = None,
) -> str:
    cap = img.get("caption") or ""
    credit_obj = img.get("credit") or {}
    credit = credit_obj.get("text") if show_credits and credit_obj.get("text") else ""
    if credit:
        if credit_obj.get("url"):
            credit_html = (
                f' <a href="{esc(credit_obj["url"])}" target="_blank" rel="noreferrer" '
                f'style="{st["credit"]}">{esc(credit)}</a>'
            )
        else:
            credit_html = f' <span style="{st["credit"]}">{esc(credit)}</span>'
    else:
        credit_html = ""
    if img.get("kind") == "generated":
        tag = f'<span style="{st["tag_gen"]}">AI 示意图</span>'
    elif img.get("kind") == "uploaded":
        tag = f'<span style="{st["tag_org"]}">上传图片</span>'
    else:
        tag = f'<span style="{st["tag_org"]}">原图</span>'
    prefix = (
        f'<span style="{st["fig_no"]}">图{figure_no}｜</span>'
        if figure_no is not None
        else ""
    )
    return (
        f'<section style="{st["figure"]}">'
        f'<img src="{esc(img.get("imageUrl"))}" alt="{esc(cap)}" style="{st["figimg"]}">'
        f'<p style="{st["figcap"]}">{prefix}{tag}{esc(cap)}{credit_html}</p>'
        "</section>"
    )


def render_wechat_html(
    article: dict[str, Any],
    illustrations: dict[str, Any] | None = None,
    research: dict[str, Any] | None = None,
    cover: dict[str, Any] | None = None,
    options: dict[str, Any] | None = None,
) -> str:
    """生成可直接粘贴进公众号编辑器的内联样式正文片段。"""
    options = options or {}
    theme_key = options.get("theme") or "clean"
    t = _WX_THEMES.get(theme_key) or _WX_THEMES["clean"]
    st = _wx_styles(theme_key)
    show_credits = options.get("showCredits") is True
    show_sources = options.get("showSources") is True
    qinglan = theme_key == "qinglan"
    show_contents = options.get("showContents") is True
    show_follow = options.get("showFollow") is True
    insert_at = options.get("insertAt") or "after-first-paragraph"

    picked: dict[Any, dict[str, Any]] = {}
    for s in (illustrations or {}).get("sections") or []:
        chosen_id = s.get("chosenId")
        c = next((x for x in (s.get("candidates") or []) if x.get("id") == chosen_id), None)
        if c is not None:
            picked[s.get("sectionId")] = c

    sources = (research or {}).get("sources") or []
    parts: list[str] = []
    if cover and cover.get("imageUrl"):
        parts.append(f'<img src="{esc(cover["imageUrl"])}" alt="封面" style="{st["cover"]}">')
    # 公众号编辑器有独立的标题输入框，正文片段不再包含文章标题
    if article.get("subtitle"):
        quote = f'<span style="{st["sub_quote"]}">“</span>' if qinglan else ""
        parts.append(f'<p style="{st["sub"]}">{quote}{esc(article["subtitle"])}</p>')

    intro = article.get("intro") or ""
    if show_sources:
        intro = readable_citations(intro, sources)
    else:
        intro = _CITATIONS.sub(r"\1", intro)
    for paragraph in split_blocks(intro):
        parts.append(_wx_block(paragraph, st))

    contents: list[tuple[str, str]] = []
    contents_at = len(parts)
    fig_no = 0

    for sec in article.get("sections") or []:
        img = picked.get(sec.get("id"))
        section_text = sec.get("markdown") or ""
        if show_sources:
            section_text = readable_citations(section_text, sources)
        else:
            section_text = _CITATIONS.sub(r"\1", section_text)
        blocks = split_blocks(section_text)
        fig_html = ""
        if img:
            fig_no += 1
            fig_html = _wx_figure(img, show_credits, st, fig_no if qinglan else None)
        pos = 1 if insert_at == "after-heading" else min(2, len(blocks))

        for i, b in enumerate(blocks):
            if i == pos and fig_html:
                parts.append(fig_html)
            heading = re.match(r"^##[ \t]+(.+)$", b) if qinglan or show_contents else None
            if heading:
                number = f"{len(contents) + 1:02d}"
                title = re.sub(r"^\d+[.、．](?!\d)\s*", "", heading[1]) if qinglan else heading[1]
                label = re.sub(r"!?\[([^]]*)\]\([^)]+\)", r"\1", title)
                contents.append((number, label))
                if qinglan:
                    num_style = (
                        f"display:inline-block;color:{t['gold']};font-size:24px;line-height:1;"
                        f"border-right:1px solid {t['accent']};padding-right:10px;"
                        "margin-right:14px;vertical-align:middle;"
                    )
                    parts.append(
                        f'<section style="{st["h2"]}">'
                        f'<span style="{num_style}">{number}</span>'
                        f'<span style="vertical-align:middle;">{_wx_inline(title, st)}</span></section>'
                    )
                else:
                    parts.append(f'<section style="{st["h2"]}">{_wx_inline(title, st)}</section>')
            else:
                parts.append(_wx_block(b, st))

        if fig_html and len(blocks) <= pos:
            parts.append(fig_html)

    if show_contents and len(contents) > 1:
        nav = [f'<section style="{st["nav"]}">', f'<p style="{st["nav_title"]}">📌 本文看点</p>']
        for i, (number, label) in enumerate(contents):
            item_style = st["nav_item_first"] if qinglan and i == 0 else st["nav_item"]
            nav.append(
                f'<p style="{item_style}"><span style="{st["nav_num"]}">{number}</span>'
                f"{_wx_inline(label, st)}</p>"
            )
        nav.append("</section>")
        parts.insert(contents_at, "".join(nav))
    if qinglan and not show_follow:
        parts.append(_wx_end(st))

    if show_sources:
        links = primary_link_sources(research)
        if sources or links:
            used = collect_used_indexes(article, len(sources))
            if used:
                listed = [sources[i] for i in used if 0 <= i < len(sources)]
                listed = [s for s in listed if s]
            else:
                listed = list(sources)
            listed = listed + links
            parts.append(f'<section style="{st["h2"]}">参考资料</section>')
            refs = [f'<ol style="{st["refs"]}">']
            for src in listed:
                date = f"，{esc(src.get('date'))}" if src.get("date") else ""
                refs.append(
                    f'<li style="{st["refs_li"]}"><a href="{esc(src.get("url"))}" '
                    f'target="_blank" rel="noreferrer" style="{st["link"]}">'
                    f"{esc(src.get('title'))}</a> "
                    f'<span style="{st["refs_src"]}">{esc(src.get("site"))}{date}</span></li>'
                )
            refs.append("</ol>")
            parts.append("".join(refs))

    if show_follow:
        if qinglan:
            parts.append(_wx_end(st))
        follow = [f'<section style="{st["follow"]}">']
        for i, text in enumerate(_FOLLOW_PARAGRAPHS):
            p_style = st["follow_p_last"] if i == len(_FOLLOW_PARAGRAPHS) - 1 else st["follow_p"]
            body = _wx_inline(text, st)
            if i == 0:
                body = body.replace(
                    f'<strong style="{st["strong"]}">',
                    f'<strong style="{st["follow_badge"]}">',
                    1,
                )
            follow.append(f'<p style="{p_style}">{body}</p>')
        follow.append("</section>")
        parts.append("".join(follow))

    return f'<section style="{st["wrap"]}">' + "\n".join(parts) + "</section>"


def wrap_wechat_html(body: str, title: Any, theme_key: str = "clean") -> str:
    t = _WX_THEMES.get(theme_key) or _WX_THEMES["clean"]
    return (
        "<!doctype html>\n"
        '<html lang="zh-CN"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1">'
        f"<title>{esc(title)}</title></head>"
        f'<body style="margin:0 auto;max-width:677px;padding:0;background-color:{t["bg"]};">'
        f"{body}</body></html>"
    )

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
