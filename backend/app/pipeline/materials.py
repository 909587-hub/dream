"""把资料搜集保存的网页正文排成大纲、正文提示词里的素材。

优先使用 `sources[].content` 整页正文，不使用资料归纳（digest）里的摘要、事实或引述；
只有旧版产物没有保存正文时，才退回检索摘要。按来源数量和总字数预算公平截断，
每条素材保留原始编号，供正文用 [n] 标注引用。
"""

from __future__ import annotations

from typing import Any

MATERIAL_TOTAL_CHARS = 48000
MATERIAL_SOURCE_CHARS = 8000
MATERIAL_PREFERRED_WEIGHT = 4

TRUNCATED_NOTE = "（正文较长，以下为原文节选，完整正文已保存在资料中）"
SUMMARY_FALLBACK_NOTE = "（未保存全文，以下仅为检索摘要）"
EMPTY_NOTE = "（未抓到正文，不要引用本条的细节或数据）"


def _source_header(index: int, source: dict[str, Any]) -> str:
    title = str(source.get("title") or "").strip() or f"资料 {index}"
    meta = [str(source.get("site") or "").strip()]
    if source.get("date"):
        meta.append(str(source["date"]).strip())
    parts = [part for part in meta if part]
    suffix = f"（{' | '.join(parts)}）" if parts else ""
    return f"[{index}] {title}{suffix}"


def _source_body(source: dict[str, Any]) -> tuple[str, str]:
    """返回（正文或回退内容，说明前缀）。"""
    content = str(source.get("content") or "").strip()
    if content:
        return content, ""
    snippet = str(source.get("snippet") or "").strip()
    if snippet:
        return snippet, SUMMARY_FALLBACK_NOTE
    return "", EMPTY_NOTE


def _normalize_indexes(sources: list[dict[str, Any]], indexes: list[int] | None) -> list[int]:
    raw = range(len(sources)) if indexes is None else indexes
    result: list[int] = []
    seen: set[int] = set()
    for idx in raw:
        if type(idx) is not int or idx in seen:
            continue
        if not (0 <= idx < len(sources)):
            continue
        source = sources[idx]
        if not isinstance(source, dict) or source.get("placeholder"):
            continue
        seen.add(idx)
        result.append(idx)
    return result


def format_materials(
    sources: list[dict[str, Any]] | None,
    indexes: list[int] | None = None,
    *,
    total_chars: int = MATERIAL_TOTAL_CHARS,
    per_source_chars: int = MATERIAL_SOURCE_CHARS,
    preferred: list[int] | None = None,
    preferred_weight: int = MATERIAL_PREFERRED_WEIGHT,
) -> str:
    """把选中的资料正文拼成可读素材块；没有可用资料时返回空字符串。

    preferred 里的编号（通常是大纲标注的重点素材）按 preferred_weight 倍分配字数配额，
    其余资料同样保留，只是每条节选更短。
    """
    sources = sources or []
    selected = _normalize_indexes(sources, indexes)
    if not selected:
        return ""
    preferred_set = set(_normalize_indexes(sources, preferred)) if preferred else set()
    weights = [preferred_weight if idx in preferred_set else 1 for idx in selected]
    total_weight = sum(weights)
    blocks: list[str] = []
    for idx, weight in zip(selected, weights, strict=True):
        source = sources[idx]
        body, note = _source_body(source)
        share = total_chars * weight // total_weight
        limit = max(1, min(per_source_chars, share))
        clipped = False
        if len(body) > limit:
            body = body[:limit].rstrip()
            clipped = True
        lines = [_source_header(idx, source)]
        if note:
            lines.append(note)
        elif clipped:
            lines.append(TRUNCATED_NOTE)
        if body:
            lines.append(body)
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks)


def content_source_indexes(research: dict[str, Any] | None) -> list[int]:
    """资料搜集里有正文的编号，用于概览统计。"""
    sources = (research or {}).get("sources") or []
    return [
        idx
        for idx, source in enumerate(sources)
        if isinstance(source, dict)
        and not source.get("placeholder")
        and str(source.get("content") or "").strip()
    ]


def usable_source_indexes(research: dict[str, Any] | None) -> list[int]:
    """资料里可用于写作的全部编号：有正文或检索摘要，且不是占位或重复页。"""
    sources = (research or {}).get("sources") or []
    return [
        idx
        for idx, source in enumerate(sources)
        if isinstance(source, dict)
        and not source.get("placeholder")
        and source.get("contentStatus") != "duplicate"
        and (str(source.get("content") or "").strip() or str(source.get("snippet") or "").strip())
    ]

def format_hard_info(digest: dict[str, Any] | None) -> str:
    """把资料归纳出的硬信息清单和一手链接排成提示词里的可核查列表。"""
    if not isinstance(digest, dict):
        return ""
    lines: list[str] = []
    for fact in digest.get("hardFacts") or []:
        if not isinstance(fact, dict) or not fact.get("point"):
            continue
        kind = str(fact.get("kind") or "硬信息").strip()
        idx = fact.get("sourceIndex")
        ref = f"（资料[{idx}]）" if type(idx) is int else ""
        lines.append(f"- [{kind}] {fact['point']}{ref}")
    links: list[str] = []
    for link in digest.get("primaryLinks") or []:
        if not isinstance(link, dict) or not link.get("url"):
            continue
        url = str(link["url"]).strip()
        if not url.startswith(("http://", "https://")):
            continue
        label = str(link.get("label") or url).strip()
        links.append(f"- {label}：{url}")
    if links:
        if lines:
            lines.append("一手链接：")
        else:
            lines.append("一手链接（可用于核对和参考资料）：")
        lines.extend(links)
    return "\n".join(lines)
