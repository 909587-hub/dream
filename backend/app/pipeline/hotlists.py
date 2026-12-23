"""全网热榜抓取、跨平台聚类与热度评分。

数据源可通过 `config/hot_sources.json` 覆盖，不存在时用内置的微博 / 百度 / 头条默认配置。
单源失败只记录在 `failed_sources`，不影响其他源；按源 URL 做 10 分钟进程内缓存。
"""

from __future__ import annotations

import asyncio
import html
import json
import re
import time
from pathlib import Path
from typing import Any

import httpx

from app.pipeline.topic_scoring import DEFAULT_SIMILARITY, bigram_similarity
from app.settings import ROOT

DEFAULT_CONFIG_PATH = ROOT / "config" / "hot_sources.json"
CACHE_TTL_S = 600
FETCH_TIMEOUT_S = 5.0
MAX_TITLE_LENGTH = 200
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0 Safari/537.36"
)

DEFAULT_SOURCES: list[dict[str, Any]] = [
    {
        "name": "微博",
        "kind": "json",
        "url": "https://weibo.com/ajax/side/hotSearch",
        "headers": {"Referer": "https://weibo.com/"},
        "path": "data.realtime",
        "title_field": "note",
        "hot_field": "num",
        "url_template": "https://s.weibo.com/weibo?q=%23{title}%23",
        "limit": 30,
        "weight": 1.0,
        "enabled": True,
    },
    {
        "name": "百度",
        "kind": "json",
        "url": "https://top.baidu.com/api/board?platform=wise&tab=realtime",
        "headers": {"Referer": "https://top.baidu.com/"},
        "path": "data.cards.0.content",
        "title_field": "word",
        "hot_field": "hotScore",
        "url_template": "https://www.baidu.com/s?wd={title}",
        "limit": 30,
        "weight": 1.0,
        "enabled": True,
    },
    {
        "name": "今日头条",
        "kind": "json",
        "url": "https://www.toutiao.com/hot-event/hot-board/?origin=toutiao_pc",
        "headers": {"Referer": "https://www.toutiao.com/"},
        "path": "data",
        "title_field": "Title",
        "hot_field": "HotValue",
        "url_field": "Url",
        "url_template": "https://www.toutiao.com/search/?keyword={title}",
        "limit": 30,
        "weight": 1.0,
        "enabled": True,
    },
]

DEFAULT_FILTERS: dict[str, Any] = {
    "keywords_include": [],
    "keywords_exclude": [],
    "max_per_source": 3,
    "min_score": 3.0,
}

_TAG_RE = re.compile(r"<[^>]+>")
_SPACE_RE = re.compile(r"\s+")


def clean_title(text: Any) -> str:
    """去 HTML 标签、反转义实体、压缩空白并截断到 200 字。"""
    s = str(text or "")
    s = _TAG_RE.sub("", s)
    s = html.unescape(s)
    s = _SPACE_RE.sub(" ", s).strip()
    return s[:MAX_TITLE_LENGTH]


def load_hot_config(path: Path | None = None) -> dict[str, Any]:
    """读取热榜配置；文件不存在或损坏时返回内置默认配置。"""
    config_path = path or DEFAULT_CONFIG_PATH
    data: dict[str, Any] = {}
    try:
        raw = json.loads(config_path.read_text(encoding="utf-8"))
        if isinstance(raw, dict):
            data = raw
    except (OSError, ValueError):
        data = {}

    sources = data.get("sources")
    if not isinstance(sources, list) or not sources:
        sources = [dict(s) for s in DEFAULT_SOURCES]
    filters = {**DEFAULT_FILTERS, **{k: v for k, v in data.items() if k != "sources"}}
    return {"sources": [s for s in sources if isinstance(s, dict)], **filters}


def _dig(payload: Any, path: str) -> Any:
    cur = payload
    for part in [p for p in str(path or "").split(".") if p]:
        if isinstance(cur, list):
            try:
                cur = cur[int(part)]
            except (ValueError, IndexError):
                return None
        elif isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _to_float(value: Any) -> float | None:
    try:
        v = float(str(value).replace(",", ""))
    except (TypeError, ValueError):
        return None
    return v if v == v else None


def parse_source(payload: Any, source: dict[str, Any]) -> list[dict[str, Any]]:
    """把单个榜单的原始 JSON 解析为统一条目：title / source / rank / hot / url。"""
    name = str(source.get("name") or "")
    raw_items = _dig(payload, str(source.get("path") or ""))
    if not isinstance(raw_items, list):
        return []
    title_field = str(source.get("title_field") or "title")
    hot_field = str(source.get("hot_field") or "hot")
    url_field = str(source.get("url_field") or "url")
    template = str(source.get("url_template") or "")
    limit = int(source.get("limit") or 30)

    items: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw_items:
        if not isinstance(entry, dict):
            continue
        title = clean_title(entry.get(title_field))
        if not title or title.lower() in seen:
            continue
        seen.add(title.lower())
        url = str(entry.get(url_field) or "")
        if not url and template:
            url = template.replace("{title}", title)
        items.append(
            {
                "title": title,
                "source": name,
                "rank": len(items) + 1,
                "hot": _to_float(entry.get(hot_field)),
                "url": url,
            }
        )
        if len(items) >= limit:
            break
    return items


# 进程内缓存：url -> (写入时间, 条目列表)
_cache: dict[str, tuple[float, list[dict[str, Any]]]] = {}


def clear_cache() -> None:
    _cache.clear()


async def fetch_source(
    source: dict[str, Any],
    *,
    client: httpx.AsyncClient | None = None,
    clock: Any = time.monotonic,
) -> list[dict[str, Any]]:
    """抓取单个榜单（带缓存）；网络或解析失败抛异常，由调用方隔离。"""
    url = str(source.get("url") or "")
    now = float(clock())
    cached = _cache.get(url)
    if cached is not None and now - cached[0] < CACHE_TTL_S:
        return cached[1]

    headers = {"User-Agent": USER_AGENT}
    for k, v in (source.get("headers") or {}).items():
        headers[str(k)] = str(v)

    async def _get(c: httpx.AsyncClient) -> list[dict[str, Any]]:
        resp = await c.get(url, headers=headers, timeout=FETCH_TIMEOUT_S)
        resp.raise_for_status()
        items = parse_source(resp.json(), source)
        _cache[url] = (float(clock()), items)
        return items

    if client is not None:
        return await _get(client)
    async with httpx.AsyncClient(follow_redirects=True) as own:
        return await _get(own)


async def fetch_all(
    config: dict[str, Any] | None = None,
    *,
    client: httpx.AsyncClient | None = None,
    clock: Any = time.monotonic,
) -> tuple[list[dict[str, Any]], list[str]]:
    """并发抓取所有启用的源，返回 (全部条目, 失败源名称)。"""
    cfg = config or load_hot_config()
    sources = [s for s in cfg.get("sources") or [] if s.get("enabled", True)]
    if not sources:
        return [], []

    results = await asyncio.gather(
        *(
            fetch_source(s, client=client, clock=clock)  # type: ignore[arg-type]
            for s in sources
        ),
        return_exceptions=True,
    )
    items: list[dict[str, Any]] = []
    failed: list[str] = []
    for source, res in zip(sources, results, strict=False):
        if isinstance(res, BaseException) or not isinstance(res, list):
            failed.append(str(source.get("name") or source.get("url") or "未知来源"))
            continue
        source["_total"] = len(res)
        for it in res:
            items.append({**it, "total": len(res), "weight": float(source.get("weight") or 1.0)})
    return items, failed


def cluster_items(
    items: list[dict[str, Any]],
    *,
    keywords_include: list[str] | None = None,
    keywords_exclude: list[str] | None = None,
    max_per_source: int = 3,
    min_score: float = 3.0,
    similarity: float = DEFAULT_SIMILARITY,
) -> list[dict[str, Any]]:
    """把多平台条目按标题 bigram 相似度聚成事件簇，并计算热度分。"""
    include = [k.lower() for k in (keywords_include or []) if str(k).strip()]
    exclude = [k.lower() for k in (keywords_exclude or []) if str(k).strip()]

    clusters: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    ordered = sorted(
        items, key=lambda it: (-float(it.get("weight") or 1.0), int(it.get("rank") or 0))
    )

    for it in ordered:
        title = clean_title(it.get("title"))
        if not title:
            continue
        low = title.lower()
        if any(k in low for k in exclude):
            continue

        target: dict[str, Any] | None = None
        for c in clusters:
            if c["sourceCount"] and it.get("source") in {m["source"] for m in c["members"]}:
                continue
            if any(bigram_similarity(title, m["title"]) >= similarity for m in c["members"]):
                target = c
                break
        src_name = str(it.get("source") or "")
        if source_counts.get(src_name, 0) >= max_per_source:
            if target is None:
                continue
            if src_name not in {m["source"] for m in target["members"]}:
                continue

        member = {
            "title": title,
            "source": src_name,
            "rank": int(it.get("rank") or 0),
            "hot": it.get("hot"),
            "url": str(it.get("url") or ""),
            "total": int(it.get("total") or 0),
        }
        if target is None:
            clusters.append(
                {
                    "title": title,
                    "members": [member],
                    "sourceCount": 1,
                    "bestRank": member["rank"],
                    "url": member["url"],
                    "_score": 0.0,
                }
            )
            source_counts[src_name] = source_counts.get(src_name, 0) + 1
        else:
            target["members"].append(member)
            target["sourceCount"] = len({m["source"] for m in target["members"]})
            target["bestRank"] = min(target["bestRank"], member["rank"])
            if not target["url"] and member["url"]:
                target["url"] = member["url"]

    out: list[dict[str, Any]] = []
    for c in clusters:
        best_rank_score = 0.0
        for m in c["members"]:
            total = m.get("total") or 0
            if total > 0:
                rank_score = 10.0 * (total - m["rank"] + 1) / total
                best_rank_score = max(best_rank_score, max(0.0, min(10.0, rank_score)))
        cross_score = min(10.0, 4.0 + 2.0 * (c["sourceCount"] - 1))
        keyword_bonus = 2.0 if any(k in c["title"].lower() for k in include) else 0.0
        heat = min(10.0, 0.5 * best_rank_score + 0.5 * cross_score + keyword_bonus)
        if heat < min_score:
            continue
        out.append(
            {
                "title": c["title"],
                "members": [
                    {k: m[k] for k in ("title", "source", "rank", "hot", "url")}
                    for m in c["members"]
                ],
                "sourceCount": c["sourceCount"],
                "bestRank": c["bestRank"],
                "heat": round(heat, 1),
                "url": c["url"],
            }
        )
    out.sort(key=lambda c: (-c["heat"], c["bestRank"]))
    return out


async def fetch_hot_clusters(
    *,
    directions: list[str] | None = None,
    config: dict[str, Any] | None = None,
    client: httpx.AsyncClient | None = None,
    clock: Any = time.monotonic,
) -> tuple[list[dict[str, Any]], list[str]]:
    """抓取 + 聚类 + 过滤；返回 (聚类列表, 失败源名称)。"""
    cfg = config or load_hot_config()
    items, failed = await fetch_all(cfg, client=client, clock=clock)
    clusters = cluster_items(
        items,
        keywords_include=list(cfg.get("keywords_include") or []) + list(directions or []),
        keywords_exclude=list(cfg.get("keywords_exclude") or []),
        max_per_source=int(cfg.get("max_per_source") or 3),
        min_score=float(cfg.get("min_score") or 3.0),
    )
    return clusters, failed
