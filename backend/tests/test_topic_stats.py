"""历史项目选题表现统计：空数据、缺字段与聚合。"""

from __future__ import annotations

from app.services.topic_stats import summarize_history


def test_summarize_history_empty_and_invalid_meta() -> None:
    empty = summarize_history([])
    assert empty["totalProjects"] == 0 and empty["withMeta"] == 0
    assert empty["avgScore"] is None

    out = summarize_history(
        [
            {"topic": "a", "meta": None},
            {"topic": "b", "meta": "junk"},
            {"topic": "c", "meta": {"keywords": ["x", "", "x"], "score": "bad"}},
        ]
    )
    assert out["totalProjects"] == 3
    assert out["withMeta"] == 1
    assert out["avgScore"] is None
    assert out["byFramework"] == []
    assert out["byType"] == []
    assert out["topKeywords"] == [{"keyword": "x", "count": 2}]


def test_summarize_history_groups_and_keyword_limit() -> None:
    projects = [
        {"topic": f"t{i}", "meta": {"framework": "清单型", "type": "hot", "score": i}}
        for i in range(1, 4)
    ]
    projects.append(
        {
            "topic": "k",
            "meta": {
                "framework": "故事型",
                "type": "evergreen",
                "score": 9,
                "keywords": [f"kw{i}" for i in range(15)],
            },
        }
    )
    out = summarize_history(projects)
    assert out["avgScore"] == 3.8
    assert out["byFramework"][0] == {"framework": "清单型", "count": 3, "avgScore": 2.0}
    assert out["byType"][0] == {"type": "hot", "count": 3, "avgScore": 2.0}
    assert len(out["topKeywords"]) == 10
