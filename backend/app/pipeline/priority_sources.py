"""基础信源：权威媒体、官方博客/公告、社交账号与 X 平台更新。

配置位于 `config/priority_sources.json`。这里负责加载、按行业筛选、
按 URL/站点匹配信源，并为选题评分提供确定性的优先加成。
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable
from urllib.parse import urlsplit

from app.settings import ROOT

DEFAULT_CONFIG_PATH = ROOT / "config" / "priority_sources.json"

KIND_LABELS = {
    "media": "权威媒体",
    "company": "官方博客/公告",
    "social": "社交账号/X",
    "x": "社交账号/X",
}

# 行业词 → 配置里的主题标签
INDUSTRY_TOPIC_ALIASES: dict[str, tuple[str, ...]] = {
    "AI": (
        "ai",
        "人工智能",
        "大模型",
        "llm",
        "生成式",
        "机器学习",
        "深度学习",
        "算力",
        "gpu",
        "智能体",
        "agent",
    ),
    "机器人": ("机器人", "具身智能", "robot", "robotics", "人形"),
    "半导体": ("半导体", "芯片", "晶圆", "存储", "光刻", "封装", "集成电路", "gpu", "算力"),
    "汽车": ("汽车", "新能源", "电动车", "自动驾驶", "特斯拉", "tesla", "车企"),
    "互联网": ("互联网", "平台", "社交", "电商", "云计算", "软件"),
    "硬件": ("硬件", "手机", "消费电子", "pc", "电脑", "芯片"),
    "科技": ("科技", "技术", "数码"),
}

GUIDE_TEXT = (
    "优先覆盖基础信源：权威媒体（如路透社、彭博、36氪、机器之心、量子位）、"
    "科技/机器人/半导体/AI 公司官方博客与公告（如特斯拉、英伟达、谷歌、Meta、AMD、"
    "DeepSeek、宇树、长鑫存储）、创始人及行业人物社交账号与 X 平台最新动态。"
)


def _clean_domain(value: Any) -> str:
    text = str(value or "").strip().lower()
    if "://" in text:
        text = urlsplit(text).netloc + urlsplit(text).path
    text = text.removeprefix("www.").strip("/")
    return text


def _normalize_source(raw: dict[str, Any]) -> dict[str, Any] | None:
    name = str(raw.get("name") or "").strip()
    if not name:
        return None
    domains = [_clean_domain(d) for d in raw.get("domains") or [] if _clean_domain(d)]
    handles = [
        str(h).strip().lower().lstrip("@")
        for h in raw.get("handles") or []
        if str(h).strip().lstrip("@")
    ]
    aliases = [str(a).strip() for a in raw.get("aliases") or [] if str(a).strip()]
    topics = [str(t).strip() for t in raw.get("topics") or [] if str(t).strip()]
    try:
        weight = float(raw.get("weight") or 1.0)
    except (TypeError, ValueError):
        weight = 1.0
    return {
        "id": str(raw.get("id") or name),
        "name": name,
        "kind": str(raw.get("kind") or "media").strip().lower(),
        "domains": domains,
        "handles": handles,
        "aliases": aliases,
        "topics": topics,
        "weight": max(0.0, min(3.0, weight)),
    }


def load_priority_sources(path: Path | str | None = None) -> list[dict[str, Any]]:
    """读取基础信源配置；缺失或格式错误时返回空列表，不影响主流程。"""
    file_path = Path(path) if path else DEFAULT_CONFIG_PATH
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    raw_sources = data.get("sources") if isinstance(data, dict) else data
    if not isinstance(raw_sources, list):
        return []
    out: list[dict[str, Any]] = []
    for raw in raw_sources:
        if not isinstance(raw, dict):
            continue
        src = _normalize_source(raw)
        if src is not None:
            out.append(src)
    return out


def industry_topics(industry: str) -> list[str]:
    text = str(industry or "").lower()
    matched: list[str] = []
    for topic, aliases in INDUSTRY_TOPIC_ALIASES.items():
        if any(alias in text for alias in aliases):
            matched.append(topic)
    return matched


def select_priority_sources(
    industry: str,
    *,
    kinds: Iterable[str] | None = None,
    limit: int | None = None,
    sources: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """按行业与权重挑选基础信源；行业匹配的排在前面。"""
    pool = sources if sources is not None else load_priority_sources()
    allowed = {str(k).lower() for k in kinds} if kinds else None
    topics = set(industry_topics(industry))
    scored: list[tuple[int, float, int, dict[str, Any]]] = []
    for idx, src in enumerate(pool):
        if allowed and src["kind"] not in allowed:
            continue
        topic_hits = len(topics & set(src["topics"])) if topics else 0
        scored.append((topic_hits, float(src.get("weight") or 1.0), -idx, src))
    scored.sort(key=lambda item: (item[0], item[1], item[2]), reverse=True)
    picked = [item[3] for item in scored]
    if limit is not None:
        picked = picked[: max(0, limit)]
    return picked


def priority_source_names(
    industry: str,
    *,
    kinds: Iterable[str] | None = None,
    limit: int = 4,
    sources: list[dict[str, Any]] | None = None,
) -> list[str]:
    picked = select_priority_sources(industry, kinds=kinds, limit=limit, sources=sources)
    return [src["name"] for src in picked]


def priority_sources_prompt(industry: str, limit: int = 24) -> str:
    """给选题模型的基础信源清单，按类型分组。"""
    picked = select_priority_sources(industry, limit=limit)
    if not picked:
        return "（未配置基础信源）"
    groups: dict[str, list[str]] = {}
    for src in picked:
        label = KIND_LABELS.get(src["kind"], src["kind"])
        groups.setdefault(label, []).append(src["name"])
    lines = []
    for label in ("权威媒体", "官方博客/公告", "社交账号/X"):
        names = groups.get(label)
        if names:
            lines.append(f"- {label}：{'、'.join(names)}")
    return "\n".join(lines) or "（未配置基础信源）"


def _host_matches(host: str, domain: str) -> bool:
    return host == domain or host.endswith(f".{domain}")


def _url_parts(url: str) -> tuple[str, str]:
    raw = str(url or "").strip()
    if not raw:
        return "", ""
    try:
        parts = urlsplit(raw if "://" in raw else f"https://{raw}")
    except ValueError:
        return "", ""
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = (parts.path or "").lower()
    return host, path


def match_priority_source(
    hit: dict[str, Any],
    sources: list[dict[str, Any]] | None = None,
) -> dict[str, Any] | None:
    """按 URL 域名/路径、站点字段和 X handle 匹配基础信源。"""
    pool = sources if sources is not None else load_priority_sources()
    host, path = _url_parts(str(hit.get("url") or ""))
    site = str(hit.get("site") or "").strip().lower().removeprefix("www.").split("/")[0]
    if not host and not site:
        return None
    for src in pool:
        for domain in src["domains"]:
            if "/" in domain:
                dom_host, dom_path = domain.split("/", 1)
                if _host_matches(host, dom_host) and path.startswith(f"/{dom_path.strip('/')}"):
                    return src
            elif (host and _host_matches(host, domain)) or (site and _host_matches(site, domain)):
                return src
        if host in ("x.com", "twitter.com"):
            for handle in src["handles"]:
                if path.startswith(f"/{handle}"):
                    return src
    return None


def matched_priority_sources(
    topic: dict[str, Any],
    topic_sources: list[dict[str, Any]] | None,
    priority_sources: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """返回某个选题引用资料中命中的基础信源（按名称去重）。"""
    if not topic_sources:
        return []
    pool = priority_sources if priority_sources is not None else load_priority_sources()
    matches: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx in topic.get("sourceIndexes") or []:
        if not isinstance(idx, int) or not (0 <= idx < len(topic_sources)):
            continue
        src = match_priority_source(topic_sources[idx], pool)
        if src and src["name"] not in seen:
            seen.add(src["name"])
            matches.append(src)
    return matches


def priority_bonus(matches: list[dict[str, Any]]) -> float:
    """基础信源加成：每个命中信源按权重累加，最多 +2 分。"""
    if not matches:
        return 0.0
    total = sum(float(m.get("weight") or 1.0) for m in matches)
    return round(min(2.0, total), 1)
