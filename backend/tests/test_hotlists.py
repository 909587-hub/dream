"""全网热榜：榜单解析、聚类、热度分、关键词过滤、失败隔离与缓存。"""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
import respx

from app.pipeline import hotlists


@pytest.fixture(autouse=True)
def _clear_hotlist_cache() -> Any:
    hotlists.clear_cache()
    yield
    hotlists.clear_cache()


def _source(**extra: Any) -> dict[str, Any]:
    return {
        "name": "测试源",
        "kind": "json",
        "url": "https://hot.test/list",
        "headers": {},
        "path": "data.items",
        "title_field": "title",
        "hot_field": "hot",
        "url_template": "https://hot.test/s?q={title}",
        "limit": 30,
        "weight": 1.0,
        "enabled": True,
        **extra,
    }


def test_parse_source_weibo_baidu_toutiao_shapes() -> None:
    weibo = {
        "data": {
            "realtime": [{"note": "话题一", "num": 1000}, {"note": "<b>话题二</b>", "num": "2000"}]
        }
    }
    items = hotlists.parse_source(
        weibo, _source(name="微博", path="data.realtime", title_field="note", hot_field="num")
    )
    assert [i["title"] for i in items] == ["话题一", "话题二"]
    assert [i["source"] for i in items] == ["微博", "微博"]
    assert [i["rank"] for i in items] == [1, 2]
    assert [i["hot"] for i in items] == [1000.0, 2000.0]
    assert items[0]["url"] == "https://hot.test/s?q=话题一"

    baidu = {"data": {"cards": [{"content": [{"word": "百度词", "hotScore": "123"}]}]}}
    bitems = hotlists.parse_source(
        baidu,
        _source(name="百度", path="data.cards.0.content", title_field="word", hot_field="hotScore"),
    )
    assert len(bitems) == 1 and bitems[0]["title"] == "百度词" and bitems[0]["hot"] == 123.0

    toutiao = {"data": [{"Title": "头条事", "HotValue": 5, "Url": "https://toutiao.test/1"}]}
    titems = hotlists.parse_source(
        toutiao,
        _source(
            name="今日头条", path="data", title_field="Title", hot_field="HotValue", url_field="Url"
        ),
    )
    assert titems[0]["url"] == "https://toutiao.test/1"


def test_parse_source_cleans_titles_and_respects_limit() -> None:
    payload = {
        "data": {"items": [{"title": "  <em>A</em>   B\n\tC  "}, {"title": "A B C"}, {"title": ""}]}
    }
    source = _source(limit=1)
    assert hotlists.parse_source(payload, source) == [
        {
            "title": "A B C",
            "source": "测试源",
            "rank": 1,
            "hot": None,
            "url": "https://hot.test/s?q=A B C",
        }
    ]
    assert hotlists.parse_source({"data": {"items": "oops"}}, source) == []
    assert hotlists.parse_source({}, source) == []
    assert len(hotlists.clean_title("x" * 500)) == 200


def test_cluster_items_cross_platform_and_heat() -> None:
    items = [
        {
            "title": "AI 编程工具发布新版本",
            "source": "微博",
            "rank": 1,
            "hot": 100,
            "url": "u1",
            "total": 2,
            "weight": 1.0,
        },
        {
            "title": "AI 编程工具发布新版本！",
            "source": "百度",
            "rank": 2,
            "hot": 90,
            "url": "u2",
            "total": 2,
            "weight": 1.0,
        },
        {
            "title": "完全无关的另一件事",
            "source": "微博",
            "rank": 2,
            "hot": 50,
            "url": "u3",
            "total": 2,
            "weight": 1.0,
        },
    ]
    clusters = hotlists.cluster_items(items, min_score=0.0)
    assert len(clusters) == 2
    merged = clusters[0]
    assert merged["title"] == "AI 编程工具发布新版本"
    assert merged["sourceCount"] == 2
    assert merged["bestRank"] == 1
    assert len(merged["members"]) == 2
    # rankScore = 10*(2-1+1)/2 = 10；crossScore = min(10, 4+2*1) = 6 → heat = 8.0
    assert merged["heat"] == 8.0
    single = clusters[1]
    assert single["sourceCount"] == 1
    # rankScore = 10*(2-2+1)/2 = 5；crossScore = 4 → heat = 4.5
    assert single["heat"] == 4.5


def test_cluster_items_filters() -> None:
    items = [
        {
            "title": "AI 工具教程",
            "source": "微博",
            "rank": 1,
            "hot": 1,
            "url": "u1",
            "total": 1,
            "weight": 1.0,
        },
        {
            "title": "明星八卦",
            "source": "微博",
            "rank": 2,
            "hot": 1,
            "url": "u2",
            "total": 1,
            "weight": 1.0,
        },
    ]
    # keywords_exclude
    clusters = hotlists.cluster_items(items, keywords_exclude=["八卦"], min_score=0.0)
    assert [c["title"] for c in clusters] == ["AI 工具教程"]

    # keywords_include：命中 +2 热度（total=1, rank=1 → rankScore=10；单源 crossScore=4）
    # heat = 0.5*10 + 0.5*4 + 2 = 9.0，封顶 10
    clusters = hotlists.cluster_items(items[:1], keywords_include=["AI"], min_score=0.0)
    assert clusters[0]["heat"] == 9.0

    # min_score 过滤
    assert hotlists.cluster_items(items, min_score=9.0) == []

    # max_per_source
    many = [
        {
            "title": f"完全不同的主题{i}号",
            "source": "微博",
            "rank": i + 1,
            "hot": 1,
            "url": f"u{i}",
            "total": 10,
            "weight": 1.0,
        }
        for i in range(5)
    ]
    clusters = hotlists.cluster_items(many, max_per_source=2, min_score=0.0)
    assert len(clusters) == 2


async def test_fetch_source_cache_and_timeout() -> None:
    client = httpx.AsyncClient()
    t = {"now": 1000.0}
    with respx.mock(assert_all_called=True) as mock:
        route = mock.get("https://hot.test/list").mock(
            return_value=httpx.Response(
                200, json={"data": {"items": [{"title": "甲"}, {"title": "乙"}]}}
            )
        )
        first = await hotlists.fetch_source(_source(), client=client, clock=lambda: t["now"])
        assert [i["title"] for i in first] == ["甲", "乙"]
        assert route.call_count == 1

        # 10 分钟内命中缓存，不发请求
        t["now"] += 599
        second = await hotlists.fetch_source(_source(), client=client, clock=lambda: t["now"])
        assert second == first
        assert route.call_count == 1

        # 过期后重新抓取
        t["now"] += 2
        await hotlists.fetch_source(_source(), client=client, clock=lambda: t["now"])
        assert route.call_count == 2
    await client.aclose()


async def test_fetch_all_isolates_single_source_failure() -> None:
    cfg = {
        "sources": [
            _source(name="好源", url="https://hot.test/ok"),
            _source(name="坏源", url="https://hot.test/bad"),
            _source(name="禁用源", url="https://hot.test/off", enabled=False),
        ],
        "keywords_include": [],
        "keywords_exclude": [],
        "max_per_source": 3,
        "min_score": 3.0,
    }
    with respx.mock(assert_all_called=False) as mock:
        mock.get("https://hot.test/ok").mock(
            return_value=httpx.Response(200, json={"data": {"items": [{"title": "好条目"}]}})
        )
        mock.get("https://hot.test/bad").mock(side_effect=httpx.ConnectTimeout("timeout"))
        items, failed = await hotlists.fetch_all(cfg)
    assert [i["title"] for i in items] == ["好条目"]
    assert failed == ["坏源"]


async def test_fetch_hot_clusters_applies_filters() -> None:
    cfg = {
        "sources": [_source(name="源A", url="https://hot.test/a")],
        "keywords_include": [],
        "keywords_exclude": ["八卦"],
        "max_per_source": 3,
        "min_score": 3.0,
    }
    payload = {"data": {"items": [{"title": "AI 新闻"}, {"title": "八卦消息"}]}}
    with respx.mock(assert_all_called=True) as mock:
        mock.get("https://hot.test/a").mock(return_value=httpx.Response(200, json=payload))
        clusters, failed = await hotlists.fetch_hot_clusters(directions=["AI"], config=cfg)
    assert failed == []
    assert [c["title"] for c in clusters] == ["AI 新闻"]


def test_load_hot_config_defaults_and_custom(tmp_path: Any) -> None:
    default_cfg = hotlists.load_hot_config(tmp_path / "missing.json")
    assert [s["name"] for s in default_cfg["sources"]] == ["微博", "百度", "今日头条"]
    assert default_cfg["max_per_source"] == 3
    assert default_cfg["min_score"] == 3.0

    custom = tmp_path / "hot.json"
    custom.write_text(
        json.dumps(
            {
                "sources": [
                    {"name": "自定义", "url": "https://x.test", "path": "d", "title_field": "t"}
                ],
                "keywords_exclude": ["广告"],
                "max_per_source": 5,
                "min_score": 2,
            }
        ),
        encoding="utf-8",
    )
    cfg = hotlists.load_hot_config(custom)
    assert [s["name"] for s in cfg["sources"]] == ["自定义"]
    assert cfg["keywords_exclude"] == ["广告"]
    assert cfg["max_per_source"] == 5
    assert cfg["min_score"] == 2

    broken = tmp_path / "broken.json"
    broken.write_text("{not json", encoding="utf-8")
    assert hotlists.load_hot_config(broken)["sources"][0]["name"] == "微博"
