"""历史项目选题表现统计：框架 / 类型分布与平均分、高频关键词。"""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Any

MAX_TOP_KEYWORDS = 10


def _group_stats(entries: list[dict[str, Any]], field: str, label: str) -> list[dict[str, Any]]:
    counts: Counter[str] = Counter()
    scores: dict[str, list[float]] = defaultdict(list)
    for entry in entries:
        value = str(entry.get(field) or "").strip()
        if not value:
            continue
        counts[value] += 1
        score = entry.get("score")
        if isinstance(score, (int, float)) and not isinstance(score, bool):
            scores[value].append(float(score))
    out: list[dict[str, Any]] = []
    for name, count in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0])):
        vals = scores.get(name) or []
        out.append(
            {
                label: name,
                "count": count,
                "avgScore": round(sum(vals) / len(vals), 1) if vals else None,
            }
        )
    return out


def summarize_history(projects: list[dict[str, Any]]) -> dict[str, Any]:
    """统计历史项目（含 requirements.topicMeta）的选题表现。

    projects 每项形如 {"topic": str, "meta": dict | None}。
    """
    total = len(projects)
    entries: list[dict[str, Any]] = []
    keywords: Counter[str] = Counter()
    for p in projects:
        meta = p.get("meta")
        if not isinstance(meta, dict):
            continue
        framework = str(meta.get("framework") or "").strip()
        ttype = str(meta.get("type") or "").strip()
        score = meta.get("score")
        entries.append({"framework": framework, "type": ttype, "score": score})
        raw_keywords = meta.get("keywords")
        if isinstance(raw_keywords, list):
            for k in raw_keywords:
                kw = str(k).strip()
                if kw:
                    keywords[kw] += 1

    valid_scores = [
        float(e["score"])
        for e in entries
        if isinstance(e.get("score"), (int, float)) and not isinstance(e.get("score"), bool)
    ]
    return {
        "totalProjects": total,
        "withMeta": len(entries),
        "avgScore": round(sum(valid_scores) / len(valid_scores), 1) if valid_scores else None,
        "byFramework": _group_stats(entries, "framework", "framework"),
        "byType": _group_stats(entries, "type", "type"),
        "topKeywords": [
            {"keyword": kw, "count": count}
            for kw, count in sorted(keywords.items(), key=lambda kv: (-kv[1], kv[0]))[
                :MAX_TOP_KEYWORDS
            ]
        ],
    }
