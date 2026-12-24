"""选题评分、过滤、去重、历史降权与配比。"""

from __future__ import annotations

from typing import Any

from app.pipeline.topic_scoring import (
    apply_backend_scoring,
    bigram_similarity,
    clamp_score,
    compute_scores,
    filter_and_rank,
    history_penalty,
    hits_blacklist,
    style_bonus,
)
from app.services.topic_profile import TopicProfile


def _topic(title: str, **extra: Any) -> dict[str, Any]:
    return {
        "id": title,
        "type": "hot",
        "title": title,
        "titleCandidates": [],
        "angles": [],
        "keywords": [],
        "sourceIndexes": [],
        "hotIndexes": [],
        "scores": {
            "heat": 5.0,
            "relevance": 5.0,
            "angleValue": 5.0,
            "styleBonus": 0.0,
            "total": 5.0,
        },
        "scoreReasons": {},
        "historyNote": "",
        **extra,
    }


def test_bigram_similarity_and_threshold() -> None:
    assert bigram_similarity("", "abc") == 0.0
    assert bigram_similarity("人工智能", "人工智能") == 1.0
    assert bigram_similarity("OpenAI 发布新模型", "OpenAI 发布新模型！") == 1.0
    assert bigram_similarity("AI 编程工具横评", "新能源车销量创新高") < 0.45
    assert bigram_similarity("DeepSeek 新版本发布", "deepseek 新版本发布啦") >= 0.45


def test_clamp_score() -> None:
    assert clamp_score(None) == 5.0
    assert clamp_score("abc") == 5.0
    assert clamp_score(float("nan")) == 5.0
    assert clamp_score(-3) == 0.0
    assert clamp_score(100) == 10.0
    assert clamp_score("7.5") == 7.5


def test_compute_scores_formula_and_recompute() -> None:
    profile = TopicProfile(content_style="观点")
    topic = {"scores": {"heat": 8, "relevance": 9, "angleValue": 7, "total": 100}}
    scores = compute_scores(topic, profile)
    assert scores["total"] == round(8 * 0.3 + 9 * 0.4 + 7 * 0.3, 1)
    assert scores["total"] == 8.1  # 忽略模型自报的 100
    assert scores["styleBonus"] == 0.0

    # 热点风格：heat >= 8 才 +2
    hot_profile = TopicProfile(content_style="热点")
    assert style_bonus(hot_profile, {}, 8.0) == 2.0
    assert style_bonus(hot_profile, {}, 7.9) == 0.0

    # 常青 heat 固定 5：5*0.3+10*0.4+10*0.3=8.5
    evergreen = {"type": "evergreen", "scores": {"heat": 5, "relevance": 10, "angleValue": 10}}
    assert compute_scores(evergreen, TopicProfile(content_style="故事"))["total"] == 8.5


def test_style_bonus_table_and_cap() -> None:
    cases = [
        ("干货", "清单型"),
        ("故事", "故事型"),
        ("情绪", "痛点型"),
        ("测评", "对比型"),
        ("观点", "热点解读型"),
    ]
    for style, framework in cases:
        profile = TopicProfile(content_style=style)
        assert style_bonus(profile, {"framework": framework}, 5.0) == 2.0
        assert (
            style_bonus(
                profile, {"framework": "热点解读型" if framework != "热点解读型" else "清单型"}, 5.0
            )
            == 0.0
        )

    # 加成加在切入价值上并封顶 10
    profile = TopicProfile(content_style="干货")
    topic = {"framework": "清单型", "scores": {"heat": 6, "relevance": 8, "angleValue": 9}}
    scores = compute_scores(topic, profile)
    assert scores["angleValue"] == 9.0
    assert scores["styleBonus"] == 2.0
    # 6*0.3 + 8*0.4 + min(10, 9+2)*0.3 = 1.8 + 3.2 + 3.0 = 8.0
    assert scores["total"] == 8.0


def test_hits_blacklist() -> None:
    blacklist = ["八卦", "DrAmA"]
    assert hits_blacklist({"title": "某明星八卦大起底"}, blacklist)
    assert hits_blacklist({"title": "正常标题", "keywords": ["drama"]}, blacklist)
    assert hits_blacklist({"title": "正常标题", "angles": ["角度", "有八卦"]}, blacklist)
    assert not hits_blacklist({"title": "AI 工具测评", "keywords": ["AI"]}, blacklist)
    assert not hits_blacklist({"title": "任何"}, [])


def test_history_penalty() -> None:
    history = [
        {"topic": "AI 编程工具深度对比", "keywords": ["编程", "AI"], "days": 3},
        {"topic": "旧话题", "keywords": [], "days": 20},
        {"topic": "太久以前", "keywords": ["早已"], "days": 60},
    ]
    # 近 7 天 -3
    penalty, note = history_penalty({"title": "编程新变化", "keywords": ["AI"]}, history)
    assert penalty == 3.0 and note == "近 7 天已写过类似话题"
    # 标题相似但无关键词
    penalty, note = history_penalty({"title": "AI 编程工具深度对比 2026"}, history)
    assert penalty == 3.0 and note == "近 7 天已写过类似话题"
    # 7–30 天 -1
    penalty, note = history_penalty({"title": "旧话题全新解读"}, history)
    assert penalty == 1.0 and note == "近 30 天已写过类似话题"
    # 超过 30 天不扣分
    penalty, note = history_penalty({"title": "早已不再热门", "keywords": ["早已"]}, history)
    assert penalty == 0.0 and note == ""
    assert history_penalty({"title": "无关"}, None) == (0.0, "")


def test_apply_backend_scoring_uses_cluster_heat_and_history() -> None:
    profile = TopicProfile(content_style="热点")
    clusters = [{"heat": 9.0}]
    topic = _topic(
        "热榜选题",
        hotIndexes=[0],
        scores={"heat": 2.0, "relevance": 8.0, "angleValue": 8.0},
    )
    scored = apply_backend_scoring([topic], profile, clusters, history=None)
    s = scored[0]["scores"]
    assert s["heat"] == 9.0
    assert s["styleBonus"] == 2.0
    # 9*0.3 + 8*0.4 + 10*0.3 = 8.9
    assert s["total"] == 8.9

    # 无热榜索引的选题用模型热度，非法索引被忽略
    plain = _topic(
        "普通选题", hotIndexes=[5], scores={"heat": 7.0, "relevance": 7.0, "angleValue": 7.0}
    )
    scored2 = apply_backend_scoring([plain], profile, clusters)[0]
    assert scored2["scores"]["heat"] == 7.0
    assert scored2["scores"]["total"] == 7.0


def test_filter_and_rank_blacklist_dedupe_and_mix() -> None:
    profile = TopicProfile(blacklist=["八卦"], max_topics=10)
    topics = [
        _topic(
            "黑名单八卦",
            scores={"heat": 9, "relevance": 9, "angleValue": 9, "styleBonus": 0, "total": 9.0},
        ),
        _topic(
            "AI 编程工具深度对比",
            scores={"heat": 9, "relevance": 9, "angleValue": 9, "styleBonus": 0, "total": 9.0},
        ),
        # 相似标题，分数更低 → 应被去重
        _topic(
            "AI 编程工具深度对比！",
            scores={"heat": 6, "relevance": 6, "angleValue": 6, "styleBonus": 0, "total": 6.0},
        ),
        *[
            _topic(
                title,
                type="evergreen",
                scores={"heat": 5, "relevance": 7, "angleValue": 7, "styleBonus": 0, "total": 6.4},
            )
            for title in ("新手入门指南", "工具清单整理", "行业术语科普")
        ],
        *[
            _topic(
                title,
                type="highfreq",
                scores={"heat": 7, "relevance": 7, "angleValue": 7, "styleBonus": 0, "total": 7.0},
            )
            for title in ("效率提升方法", "职场沟通技巧", "学习路径规划")
        ],
    ]
    kept, stats = filter_and_rank(topics, profile, limit=6)
    assert stats["candidates"] == len(topics)
    assert stats["filteredBlacklist"] == 1
    assert stats["filteredDuplicate"] == 1
    titles = [t["title"] for t in kept]
    assert "黑名单八卦" not in titles
    assert titles.count("AI 编程工具深度对比") == 1
    assert "AI 编程工具深度对比！" not in titles
    assert len(kept) == 6
    # 排序：总分降序
    totals = [t["scores"]["total"] for t in kept]
    assert totals == sorted(totals, reverse=True)
    # 配比：limit=6 → 常青 1 条、高频 1 条，其余补热点或其他
    types = [t["type"] for t in kept]
    assert types.count("evergreen") >= 1
    assert types.count("highfreq") >= 1

    # 某类不足时用其他类补足；仍不足则 short 标记
    limited, stats2 = filter_and_rank(
        [
            _topic(
                f"热点{i}",
                scores={"heat": 7, "relevance": 7, "angleValue": 7, "styleBonus": 0, "total": 7.0},
            )
            for i in range(5)
        ],
        profile,
        limit=6,
    )
    assert stats2["kept"] == 5
    assert stats2["short"] == 0


def test_filter_and_rank_short_flag_and_zero_limit() -> None:
    profile = TopicProfile()
    topics = [
        _topic(
            "选题",
            scores={"heat": 7, "relevance": 7, "angleValue": 7, "styleBonus": 0, "total": 7.0},
        )
    ]
    kept, stats = filter_and_rank(topics, profile, limit=10)
    assert stats["kept"] == 1
    assert stats["short"] == 0  # 候选本身就不足 10 条，不算配额缺口

    kept2, stats2 = filter_and_rank(topics, profile, limit=0)
    assert kept2 == []
    assert stats2["kept"] == 0


def test_filter_and_rank_excludes_previous_topics() -> None:
    profile = TopicProfile()
    topics = [
        _topic(
            "国产算力落地：从租赁价格看推理成本",
            scores={"heat": 9, "relevance": 9, "angleValue": 9, "styleBonus": 0, "total": 9.0},
        ),
        _topic(
            "端侧大模型的下一战",
            scores={"heat": 8, "relevance": 8, "angleValue": 8, "styleBonus": 0, "total": 8.0},
        ),
        _topic(
            "算力租赁价格新变化",
            scores={"heat": 7, "relevance": 7, "angleValue": 7, "styleBonus": 0, "total": 7.0},
        ),
    ]
    kept, stats = filter_and_rank(
        topics, profile, exclude=["国产算力落地：从租赁价格看推理成本"], limit=10
    )
    titles = [t["title"] for t in kept]
    assert "国产算力落地：从租赁价格看推理成本" not in titles
    assert stats["filteredExcluded"] == 1
    # 空/空白排除项不生效
    kept2, stats2 = filter_and_rank(topics, profile, exclude=["  ", ""], limit=10)
    assert len(kept2) == 3
    assert stats2["filteredExcluded"] == 0
