"""第 3 步：大纲 → 正文。

逐节生成而非一次成文：每节能拿到完整大纲 + 上一节结尾，保证衔接自然又不超上下文。
"""

from __future__ import annotations

import re
from typing import Any

from app.pipeline.common import noop, report
from app.providers.llm import complete

SYSTEM = """你是专业撰稿人。按要求写出文章中的**一个章节**，直接输出正文 Markdown。
规则：
1. 只写当前章节，不要写其他章节的内容，不要写全文总结（除非当前就是结尾章节）。
2. 章节标题用 "## " 开头，正文分段，可用加粗强调关键结论。
3. 用到数据和事实时必须依据给定资料，并在句末用 [n] 标注资料编号；资料里没有的数字一律不写。
4. 不要出现"本节将介绍""综上所述"这类空话套话，直接进入内容。
5. 不要自己插入图片语法，配图由后续流程处理。"""


def _identity_index(items: list[Any], target: Any) -> int:
    """复刻 JS Array.indexOf：对象按引用相等查找。"""
    for idx, item in enumerate(items):
        if item is target:
            return idx
    return -1


async def run_content(
    outline: dict[str, Any],
    research: dict[str, Any] | None = None,
    on_progress: Any = noop,
) -> dict[str, Any]:
    research = research or {}
    sources: list[dict[str, Any]] = research.get("sources") or []
    facts: list[dict[str, Any]] = (research.get("digest") or {}).get("facts") or []
    quotes: list[dict[str, Any]] = (research.get("digest") or {}).get("quotes") or []

    outline_sections = outline.get("sections") or []
    outline_brief = "\n".join(
        f"{i + 1}. {s.get('heading')}{f' —— {s.get("summary")}' if s.get('summary') else ''}"
        for i, s in enumerate(outline_sections)
    )

    sections: list[dict[str, Any]] = []
    prev_tail = ""
    total = len(outline_sections)

    for i, s in enumerate(outline_sections):
        await report(
            on_progress,
            {
                "stage": "section",
                "index": i,
                "total": total,
                "message": f"正在撰写第 {i + 1}/{total} 节：{s.get('heading')}",
            },
        )

        source_indexes = s.get("sourceIndexes") or []
        # 只把本节引用到的资料喂进去，避免上下文膨胀和跑题
        if source_indexes:
            cited: list[tuple[int, dict[str, Any]]] = []
            for n in source_indexes:
                if isinstance(n, int) and not isinstance(n, bool) and 0 <= n < len(sources):
                    src = sources[n]
                    if isinstance(src, dict):
                        cited.append((_identity_index(sources, src), src))
        else:
            cited = list(enumerate(sources[:6]))

        if cited:
            source_block = "\n".join(
                f"[{n}] {src.get('title')}（{src.get('site')}）\n     {src.get('snippet')}"
                for n, src in cited
            )
        else:
            source_block = "（无指定资料，请只写可靠的通识内容，不要编造数据）"

        relevant_facts = "\n".join(
            f"- {f.get('point')} [{f.get('sourceIndex')}]"
            for f in facts
            if not source_indexes or f.get("sourceIndex") in source_indexes
        )

        relevant_quotes = ""
        if i == 0 or source_indexes:
            relevant_quotes = "\n".join(
                f"- {q.get('speaker') or '相关人士'}：「{q.get('text')}」"
                for q in quotes
                if not source_indexes or q.get("sourceIndex") in source_indexes
            )

        if i == 0:
            position = "这是文章的开篇章节，需要迅速建立问题意识，抓住读者。"
        elif i == total - 1:
            position = "这是文章的收尾章节，需要收束全文、给出判断或展望，但不要流水账式复述前文。"
        else:
            position = "这是文章的中间章节，承接上文、推进论述。"

        points = s.get("points") or []
        points_block = "\n".join(f"- {p}" for p in points) if points else "- （按章节标题自行展开）"
        facts_block = (
            f"\n关键事实（可直接引用，务必带 [n] 标注）：\n{relevant_facts}"
            if relevant_facts
            else ""
        )
        quotes_block = f"\n可用引述：\n{relevant_quotes}" if relevant_quotes else ""
        prev_block = (
            f"\n上一节的结尾是：「...{prev_tail}」，请自然承接，不要重复其措辞。"
            if prev_tail
            else ""
        )

        subtitle_line = f"导语：{outline.get('subtitle')}\n" if outline.get("subtitle") else ""
        prompt = (
            f"文章标题：{outline.get('title')}\n"
            f"{subtitle_line}"
            f"核心角度：{outline.get('angle') or '（未指定）'}\n"
            f"目标读者：{outline.get('audience') or '泛科技读者'}\n"
            f"语言风格：{outline.get('tone') or '专业、克制'}\n"
            f"\n"
            f"全文大纲：\n"
            f"{outline_brief}\n"
            f"\n"
            f"────────────────\n"
            f"现在写第 {i + 1} 节：{s.get('heading')}\n"
            f"{position}\n"
            f"本节要讲清楚：{s.get('summary') or '（见要点）'}\n"
            f"必须覆盖的要点：\n"
            f"{points_block}\n"
            f"建议字数：{s.get('wordBudget')} 字左右\n"
            f"\n"
            f"可用资料：\n"
            f"{source_block}\n"
            f"{facts_block}\n"
            f"{quotes_block}\n"
            f"{prev_block}"
        )

        comp = await complete("writer", system=SYSTEM, prompt=prompt)
        body = clean_body(comp.text, s.get("heading") or "")

        sections.append(
            {
                "id": s.get("id"),
                "heading": s.get("heading"),
                "markdown": body,
                "words": count_words(body),
                "imageHint": s.get("imageHint"),
                "sourceIndexes": source_indexes,
            }
        )

        prev_tail = re.sub(r"\s+", " ", body)[-120:]

    markdown = "\n\n".join(sec["markdown"] for sec in sections)

    return {
        "title": outline.get("title"),
        "subtitle": outline.get("subtitle"),
        "sections": sections,
        "markdown": markdown,
        "words": count_words(markdown),
    }


def clean_body(text: str, heading: str) -> str:
    """去掉模型爱加的围栏、重复标题，并保证有且只有一个 ## 标题。"""
    t = re.sub(r"^\s*```(?:markdown|md)?\s*", "", text or "", flags=re.IGNORECASE)
    t = re.sub(r"\s*```\s*$", "", t).strip()

    # 模型有时会写 # 一级标题，降级成 ##
    t = re.sub(r"^#\s+", "## ", t, flags=re.MULTILINE)

    if not re.match(r"^##\s+", t):
        t = f"## {heading}\n\n{t}"
    return t.strip()


def count_words(text: str) -> int:
    """中文按字算，英文按词算。"""
    plain = re.sub(r"[#*>`\-\[\]()]", " ", str(text or ""))
    cjk = len(re.findall(r"[\u4e00-\u9fa5]", plain))
    latin = len(re.findall(r"[A-Za-z]+", plain))
    return cjk + latin
