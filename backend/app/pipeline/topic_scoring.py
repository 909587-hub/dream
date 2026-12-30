"""选题的确定性评分、过滤、去重与配比（不调模型，纯函数）。

所有分数 0–10：
    总分 = 热度 × 0.3 + 相关度 × 0.4 + 切入价值 × 0.3
风格加成加在「切入价值」上并封顶 10。
"""

from __future__ import annotations

import re
from typing import Any

from app.pipeline.priority_sources import matched_priority_sources, priority_bonus
from app.services.topic_profile import TopicProfile

DEFAULT_SIMILARITY = 0.45
HISTORY_RECENT_DAYS = 7
HISTORY_MAX_DAYS = 30

_SKIP_CHARS = re.compile(r"[\s\W_]+", re.UNICODE)

# 内容风格 → 建议框架 / 关键词条件（用于确定性风格加成）
_STYLE_FRAMEWORK = {
    "干货": "清单型",
    "故事": "故事型",
    "情绪": "痛点型",
    "测评": "对比型",
}


def _normalize_text(text: str) -> str:
    return _SKIP_CHARS.sub("", str(text or "").lower())


def _bigrams(text: str) -> set[str]:
    norm = _normalize_text(text)
    if not norm:
        return set()
    if len(norm) == 1:
        return {norm}
    return {norm[i : i + 2] for i in range(len(norm) - 1)}


def bigram_similarity(a: str, b: str) -> float:
    """字符 bigram 的 Jaccard 相似度（0–1）。"""
    ba, bb = _bigrams(a), _bigrams(b)
    if not ba or not bb:
        return 0.0
    return len(ba & bb) / len(ba | bb)


def clamp_score(value: Any, default: float = 5.0) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    if v != v or v in (float("inf"), float("-inf")):  # NaN / inf
        return default
    return max(0.0, min(10.0, v))


def style_bonus(profile: TopicProfile, topic: dict[str, Any], heat: float) -> float:
    """内容风格加成，最多 +2；按固定规则计算，不看模型自报。"""
    style = profile.content_style
    if style == "热点":
        return 2.0 if heat >= 8 else 0.0
    framework = str(topic.get("framework") or "")
    if style == "观点":
        return 2.0 if framework == "热点解读型" else 0.0
    expected = _STYLE_FRAMEWORK.get(style)
    if expected and framework == expected:
        return 2.0
    return 0.0


def compute_scores(
    topic: dict[str, Any],
    profile: TopicProfile,
    *,
    heat_override: float | None = None,
) -> dict[str, float]:
    raw_scores: Any = topic.get("scores")
    raw: dict[str, Any] = raw_scores if isinstance(raw_scores, dict) else {}
    heat = clamp_score(heat_override if heat_override is not None else raw.get("heat"))
    relevance = clamp_score(raw.get("relevance"))
    angle = clamp_score(raw.get("angleValue"))
    bonus = style_bonus(profile, topic, heat)
    effective_angle = min(10.0, angle + bonus)
    total = round(0.3 * heat + 0.4 * relevance + 0.3 * effective_angle, 1)
    return {
        "heat": round(heat, 1),
        "relevance": round(relevance, 1),
        "angleValue": round(angle, 1),
        "styleBonus": bonus,
        "total": total,
    }


def hits_blacklist(topic: dict[str, Any], blacklist: list[str]) -> bool:
    words = [w.lower() for w in blacklist if w]
    if not words:
        return False
    texts = [str(topic.get("title") or "")]
    texts += [str(x) for x in topic.get("titleCandidates") or []]
    texts += [str(x) for x in topic.get("angles") or []]
    texts += [str(x) for x in topic.get("keywords") or []]
    texts.append(str(topic.get("angle") or ""))
    haystack = "\n".join(texts).lower()
    return any(w in haystack for w in words)


def history_penalty(
    topic: dict[str, Any], history: list[dict[str, Any]] | None
) -> tuple[float, str]:
    """对已写过的选题降权：近 7 天 -3，7–30 天 -1。返回 (扣分, 提示文案)。"""
    if not history:
        return 0.0, ""
    title = str(topic.get("title") or "")
    keywords = [str(k).lower() for k in topic.get("keywords") or [] if str(k).strip()]
    best_days: float | None = None
    for entry in history:
        if not isinstance(entry, dict):
            continue
        days = entry.get("days")
        if not isinstance(days, (int, float)) or days > HISTORY_MAX_DAYS or days < 0:
            continue
        matched = False
        past_keywords = [str(k).lower() for k in entry.get("keywords") or [] if str(k).strip()]
        if keywords and past_keywords and set(keywords) & set(past_keywords):
            matched = True
        past_title = str(entry.get("topic") or "")
        if not matched and bigram_similarity(title, past_title) >= DEFAULT_SIMILARITY:
            matched = True
        if not matched:
            cur_norm, past_norm = _normalize_text(title), _normalize_text(past_title)
            if len(past_norm) >= 2 and (past_norm in cur_norm or cur_norm in past_norm):
                matched = True
        if matched and (best_days is None or days < best_days):
            best_days = float(days)
    if best_days is None:
        return 0.0, ""
    if best_days < HISTORY_RECENT_DAYS:
        return 3.0, "近 7 天已写过类似话题"
    return 1.0, "近 30 天已写过类似话题"


def apply_backend_scoring(
    topics: list[dict[str, Any]],
    profile: TopicProfile,
    clusters: list[dict[str, Any]],
    history: list[dict[str, Any]] | None = None,
    *,
    sources: list[dict[str, Any]] | None = None,
    priority_sources: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    """按后端规则重算分数：热榜聚类热度覆盖模型热度，再叠加风格加成、基础信源加成与历史降权。"""
    out: list[dict[str, Any]] = []
    for topic in topics:
        heat_override: float | None = None
        hot_indexes = topic.get("hotIndexes") or []
        heats = [
            clamp_score(clusters[i].get("heat"), 5.0)
            for i in hot_indexes
            if isinstance(i, int) and 0 <= i < len(clusters)
        ]
        if heats:
            heat_override = max(heats)
        scores = compute_scores(topic, profile, heat_override=heat_override)
        matches = (
            matched_priority_sources(topic, sources, priority_sources)
            if sources is not None
            else []
        )
        source_bonus = priority_bonus(matches)
        if sources is not None:
            scores["sourceBonus"] = source_bonus
            if source_bonus:
                scores["total"] = min(10.0, round(scores["total"] + source_bonus, 1))
        penalty, note = history_penalty(topic, history)
        if penalty:
            scores["total"] = max(0.0, round(scores["total"] - penalty, 1))
        reasons = topic.get("scoreReasons")
        reasons = reasons if isinstance(reasons, dict) else {}
        topic = {
            **topic,
            "scores": scores,
            "scoreReasons": {
                "heat": str(reasons.get("heat") or ""),
                "relevance": str(reasons.get("relevance") or ""),
                "angleValue": str(reasons.get("angleValue") or ""),
            },
            "prioritySources": [m["name"] for m in matches],
            "historyNote": note,
        }
        out.append(topic)
    return out


def _mix(
    topics: list[dict[str, Any]],
    limit: int,
) -> tuple[list[dict[str, Any]], bool]:
    """按类型配比取前 N 条：热点为主，常青/高频各留少量名额；不足时相互补足。"""
    if limit <= 0:
        return [], False
    evergreen_quota = min(3, max(1, int(limit * 0.3)))
    highfreq_quota = min(3, max(1, int(limit * 0.25)))
    hot_quota = max(0, limit - evergreen_quota - highfreq_quota)

    buckets: dict[str, list[dict[str, Any]]] = {"hot": [], "evergreen": [], "highfreq": []}
    for t in topics:
        raw_type = t.get("type")
        ttype = raw_type if isinstance(raw_type, str) and raw_type in buckets else "hot"
        buckets[ttype].append(t)
    for bucket in buckets.values():
        bucket.sort(key=lambda t: t["scores"]["total"], reverse=True)

    chosen: list[dict[str, Any]] = []
    quotas = {"hot": hot_quota, "evergreen": evergreen_quota, "highfreq": highfreq_quota}
    for key in ("hot", "evergreen", "highfreq"):
        chosen.extend(buckets[key][: quotas[key]])
    short = len(chosen) < limit and sum(len(b) for b in buckets.values()) >= limit
    if len(chosen) < limit:
        taken = {id(t) for t in chosen}
        rest = [t for t in topics if id(t) not in taken]
        rest.sort(key=lambda t: t["scores"]["total"], reverse=True)
        chosen.extend(rest[: limit - len(chosen)])
    chosen.sort(key=lambda t: t["scores"]["total"], reverse=True)
    return chosen[:limit], short


def _matches_excluded(title: str, excluded: list[str]) -> bool:
    cur_norm = _normalize_text(title)
    for ex in excluded:
        if bigram_similarity(title, ex) >= DEFAULT_SIMILARITY:
            return True
        ex_norm = _normalize_text(ex)
        if len(ex_norm) >= 2 and (ex_norm in cur_norm or cur_norm in ex_norm):
            return True
    return False


def filter_and_rank(
    topics: list[dict[str, Any]],
    profile: TopicProfile,
    *,
    history: list[dict[str, Any]] | None = None,
    exclude: list[str] | None = None,
    limit: int = 10,
) -> tuple[list[dict[str, Any]], dict[str, int]]:
    """黑名单淘汰 → 排除已展示选题 → 按分数排序 → 相似标题去重 → 按配比取前 N 条。"""
    candidates = len(topics)
    filtered_blacklist = 0
    filtered_excluded = 0
    excluded_titles = [str(x).strip() for x in (exclude or []) if str(x).strip()]
    kept: list[dict[str, Any]] = []
    for t in topics:
        if hits_blacklist(t, profile.blacklist):
            filtered_blacklist += 1
            continue
        if excluded_titles and _matches_excluded(str(t.get("title") or ""), excluded_titles):
            filtered_excluded += 1
            continue
        kept.append(t)

    kept.sort(key=lambda t: t["scores"]["total"], reverse=True)
    deduped: list[dict[str, Any]] = []
    filtered_duplicate = 0
    for t in kept:
        title = str(t.get("title") or "")
        if any(
            bigram_similarity(title, str(k.get("title") or "")) >= DEFAULT_SIMILARITY
            for k in deduped
        ):
            filtered_duplicate += 1
            continue
        deduped.append(t)

    mixed, short = _mix(deduped, limit)
    stats = {
        "candidates": candidates,
        "kept": len(mixed),
        "filteredBlacklist": filtered_blacklist,
        "filteredExcluded": filtered_excluded,
        "filteredDuplicate": filtered_duplicate,
        "short": int(short),
    }
    return mixed, stats
