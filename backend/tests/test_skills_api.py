"""Skill 清单与提交预览接口测试：预览不调用模型，只暴露将提交的输入、提示词与输出契约。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import create_project, wait_job

RESEARCH: dict[str, Any] = {
    "brief": {
        "theme": "AI 芯片行业搜集范围",
        "question": "价格战怎么打起来的",
        "avoid": "写成股评",
    },
    "topic": "AI 芯片价格战背后的算力账",
    "angles": ["AI 芯片 价格战"],
    "sources": [
        {
            "title": "来源一",
            "url": "https://s/1",
            "site": "s.com",
            "date": "2026-01-01",
            "snippet": "摘要一",
            "content": "来源一的完整正文，包含成本结构数据。",
            "contentStatus": "ok",
        },
        {
            "title": "来源二",
            "url": "https://s/2",
            "site": "t.com",
            "date": "",
            "snippet": "摘要二",
            "content": "来源二的完整正文。",
            "contentStatus": "ok",
        },
    ],
    "digest": {
        "summary": "资料概述",
        "angles": ["成本"],
        "facts": [{"point": "事实一", "sourceIndex": 0}],
        "quotes": [{"text": "原话", "speaker": "某人", "sourceIndex": 1}],
        "gaps": ["缺数据"],
    },
    "degraded": False,
    "note": "",
}

OUTLINE: dict[str, Any] = {
    "title": "算力账本",
    "subtitle": "副标题",
    "angle": "成本结构决定降价空间",
    "audience": "公众号读者",
    "targetWords": 2000,
    "sections": [
        {
            "id": "s1",
            "heading": "价格战怎么打起来的",
            "summary": "梳理降价节奏",
            "points": ["事实一意味着什么"],
            "sourceIndexes": [0],
            "imageHint": "芯片产线",
            "wordBudget": 800,
        },
        {
            "id": "s2",
            "heading": "成本从哪里省",
            "summary": "拆解成本",
            "points": ["成本结构"],
            "sourceIndexes": [],
            "imageHint": "晶圆",
            "wordBudget": 800,
        },
    ],
}

ARTICLE: dict[str, Any] = {
    "title": "算力账本",
    "subtitle": "副标题",
    "intro": "前言段落。",
    "words": 1200,
    "markdown": "前言段落。\n\n## 价格战怎么打起来的\n\n正文一 [0]。\n\n## 成本从哪里省\n\n正文二。",
    "sections": [
        {
            "id": "s1",
            "heading": "价格战怎么打起来的",
            "markdown": "## 价格战怎么打起来的\n\n正文一 [0]。",
            "words": 600,
            "imageHint": "芯片产线",
            "sourceIndexes": [0],
        },
        {
            "id": "s2",
            "heading": "成本从哪里省",
            "markdown": "## 成本从哪里省\n\n正文二。",
            "words": 600,
            "imageHint": "晶圆",
            "sourceIndexes": [],
        },
    ],
}

ILLUSTRATIONS: dict[str, Any] = {
    "sections": [
        {
            "sectionId": "s1",
            "heading": "价格战怎么打起来的",
            "query": "",
            "chosenId": "img1",
            "candidates": [
                {
                    "id": "img1",
                    "kind": "original",
                    "imageUrl": "https://img/a.jpg",
                }
            ],
        }
    ],
    "degraded": False,
    "note": "",
}


def _seed(
    client: TestClient,
    register: Any,
    *,
    with_illustrations: bool = False,
    outline: dict[str, Any] | None = None,
) -> str:
    def put_step(pid: str, step: str, result: Any) -> None:
        async def _handler(_ctx: Any) -> Any:
            return result

        register(step, _handler)
        res = client.post(f"/api/projects/{pid}/steps/{step}", json={})
        assert res.status_code == 202, res.text
        wait_job(client, res.json()["job_id"], ("succeeded",))

    p = create_project(client, topic="AI 芯片价格战背后的算力账")
    pid = p["id"]
    put_step(pid, "research", RESEARCH)
    put_step(pid, "outline", outline or OUTLINE)
    put_step(pid, "content", ARTICLE)
    if with_illustrations:
        put_step(pid, "illustrate", ILLUSTRATIONS)
    return pid


def _preview(client: TestClient, pid: str, skill: str, params: dict[str, Any] | None = None) -> Any:
    res = client.post(
        f"/api/projects/{pid}/skills/{skill}/preview",
        json={"params": params or {}},
    )
    assert res.status_code == 200, res.text
    return res.json()


def test_list_skills_manifest(client: TestClient) -> None:
    res = client.get("/api/skills")
    assert res.status_code == 200
    skills = res.json()["skills"]
    keys = [s["key"] for s in skills]
    assert keys == [
        "topic",
        "research",
        "outline",
        "content",
        "illustrate",
        "layout",
        "cover",
    ]
    for skill in skills:
        assert skill["name"]
        assert skill["version"]
        assert skill["description"]
        assert isinstance(skill["outputs"], list) and skill["outputs"]
    by_key = {s["key"]: s for s in skills}
    assert by_key["layout"]["models"] == []
    assert by_key["topic"]["runnable"] is False
    assert "apiKey" not in res.text and "api_key" not in res.text


def test_preview_unknown_project_or_skill(client: TestClient) -> None:
    p = create_project(client)
    assert client.post(f"/api/projects/{p['id']}/skills/nope/preview", json={}).status_code == 404
    assert client.post("/api/projects/nope/skills/outline/preview", json={}).status_code == 404


def test_topic_preview_shows_topic_notes_and_prompt(client: TestClient) -> None:
    p = create_project(client, topic="原始标题")
    client.put(
        f"/api/projects/{p['id']}",
        json={"requirements": {"words": 2000, "style": "克制", "extra": "重点写成本"}},
    )
    data = _preview(
        client,
        p["id"],
        "topic",
        {"topic": "AI 芯片价格战", "notes": "重点解释成本结构"},
    )
    assert data["skill"]["key"] == "topic"
    inputs = {i["key"]: i for i in data["inputs"]}
    assert inputs["topic"]["value"] == "AI 芯片价格战"
    assert "重点解释成本结构" in inputs["notes"]["value"]
    assert "重点写成本" in inputs["notes"]["value"]
    call = data["calls"][0]
    assert call["role"] == "outline"
    assert call["provider"] and call["model"]
    assert "公众号内容编辑" in call["system"]
    assert "不预设文章结构、论点或写法" in call["system"]
    assert "AI 芯片价格战" in call["prompt"]
    assert "重点解释成本结构" in call["prompt"]
    assert "重点写成本" in call["prompt"]
    assert "api_key" not in str(data).lower() and "apikey" not in str(data).lower()
    assert [o["key"] for o in data["outputs"]] == ["theme", "question", "avoid"]


def test_research_preview_unconfirmed_and_confirmed(client: TestClient) -> None:
    p = create_project(client, topic="AI 芯片")
    data = _preview(client, p["id"], "research")
    calls = data["calls"]
    assert [c["key"] for c in calls] == ["angles", "search", "image_search", "digest"]
    assert calls[0]["prompt"] == "选题：AI 芯片"
    assert "互补检索词" in calls[0]["system"]
    assert calls[1]["kind"] == "search"
    assert calls[1]["limit"] == 8
    assert calls[1]["intent"] == "research"
    assert calls[2]["kind"] == "search"
    assert calls[2]["limit"] == 10
    assert calls[2]["intent"] == "image"
    assert "运行时插入" in calls[3]["prompt"]
    assert "检索结果：" in calls[3]["prompt"]

    confirmed = {"theme": "AI 芯片产业", "question": "值", "avoid": "值"}
    data2 = _preview(client, p["id"], "research", {"brief": confirmed})
    assert "已确认的搜集方向" in data2["calls"][0]["prompt"]
    assert "AI 芯片产业" in data2["calls"][0]["prompt"]
    assert "AI 芯片产业" in data2["calls"][3]["prompt"]
    assert {i["key"]: i for i in data2["inputs"]}["brief"]["present"] is True

    # 缺少主题的 brief 会被忽略并提示
    data3 = _preview(client, p["id"], "research", {"brief": {"theme": ""}})
    assert any("缺少主题" in w for w in data3["warnings"])


def test_outline_preview_uses_same_prompt_as_execution(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    data = _preview(client, pid, "outline")
    call = data["calls"][0]
    assert call["role"] == "outline"
    assert "公众号主编" in call["system"]
    assert "AI 芯片行业搜集范围" not in call["prompt"]
    assert "创作方向：" not in call["prompt"] and "搜集方向：" not in call["prompt"]
    assert "来源一的完整正文，包含成本结构数据。" in call["prompt"]
    assert "来源一" in call["prompt"]
    assert "摘要一" not in call["prompt"]
    assert "事实一" not in call["prompt"] and "资料概述" not in call["prompt"]
    inputs = {i["key"]: i for i in data["inputs"]}
    assert inputs["research"]["present"] is True
    assert "2 条资料" in inputs["research"]["summary"]
    assert "2 条含正文" in inputs["research"]["summary"]
    assert "style" not in inputs["requirements"]["value"]
    assert "tone" not in [o["key"] for o in data["outputs"]]


def test_previews_use_default_author_override(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    old_author = {"name": "旧角色", "style": "旧风格"}
    new_author = {"name": "阑夕（科技观察）", "style": "观察体商业评论", "habits": "判断先行"}
    client.put(
        f"/api/projects/{pid}",
        json={"requirements": {"words": 2000, "author": old_author}},
    )

    for skill in ("research", "outline", "content"):
        data = _preview(client, pid, skill, {"author": new_author})
        prompts = "\n".join(c.get("prompt", "") for c in data["calls"])
        assert "创作角色：阑夕（科技观察）" in prompts, skill
        assert "语言风格：观察体商业评论" in prompts, skill
        assert "写作习惯：判断先行" in prompts, skill
        assert "旧风格" not in prompts, skill


def test_outline_preview_without_research_warns(client: TestClient) -> None:
    p = create_project(client, topic="单独选题")
    data = _preview(client, p["id"], "outline")
    assert any("尚未搜集资料" in w for w in data["warnings"])
    assert "（暂无资料" in data["calls"][0]["prompt"]


def test_content_preview_short_mode(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    data = _preview(client, pid, "content")
    assert data["params"] == {"mode": "full", "targetWords": 2000}
    calls = data["calls"]
    assert [c["key"] for c in calls] == ["write"]
    assert calls[0]["role"] == "writer"
    assert "公众号读者" in calls[0]["system"]
    assert "参考素材（资料原文，是论证用的证据库，不是写作提纲" in calls[0]["prompt"]
    assert "[0] 来源一" in calls[0]["prompt"]
    # 来源二没有被大纲 sourceIndexes 提到，也要进入正文提示词
    assert "[1] 来源二" in calls[0]["prompt"]
    assert "来源一的完整正文，包含成本结构数据。" in calls[0]["prompt"]
    assert "摘要一" not in calls[0]["prompt"]
    assert "素材要点" not in calls[0]["prompt"] and "可用引述" not in calls[0]["prompt"]
    assert "- 事实一 [0]" not in calls[0]["prompt"]
    assert "某人：「原话」" not in calls[0]["prompt"]
    assert "缺数据" not in calls[0]["prompt"]
    assert "原始选题：AI 芯片价格战背后的算力账" in calls[0]["prompt"]
    assert "AI 芯片行业搜集范围" not in calls[0]["prompt"]
    assert any("可用素材：2 条" in n for n in data["notes"])
    assert [o["key"] for o in data["outputs"]][-1] == "words"


def test_content_preview_long_article_uses_whole_prompt(client: TestClient, register: Any) -> None:
    long_outline = {**OUTLINE, "targetWords": 4200}
    pid = _seed(client, register, outline=long_outline)
    data = _preview(client, pid, "content")
    assert data["params"] == {"mode": "full", "targetWords": 4200}
    assert [c["key"] for c in data["calls"]] == ["write"]
    call = data["calls"][0]
    assert call["system"].startswith("文章类型：")
    assert "优先级：文章类型要求 > 作者档案 > 下面的通用规则" in call["system"]
    assert "你是指定角色本人" in call["system"]
    assert "一次写成完整文章" in call["system"]
    assert "1. （id：s1）价格战怎么打起来的" in call["prompt"]
    assert "2. （id：s2）成本从哪里省" in call["prompt"]
    assert "全文含前言和小标题共约4200字" in call["prompt"]
    assert any("整篇写作模式：目标 4200 字，一次写成完整文章" in n for n in data["notes"])
    assert not any("分节写作模式" in n for n in data["notes"])


def test_content_preview_missing_outline_is_not_ready(client: TestClient) -> None:
    p = create_project(client)
    data = _preview(client, p["id"], "content")
    assert data["ready"] is False
    assert data["calls"] == []
    assert any("缺少输入：大纲" in w for w in data["warnings"])


def test_illustrate_preview_reflects_options(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    data = _preview(client, pid, "illustrate", {"verify": True, "fallback": True})
    call_keys = [c["key"] for c in data["calls"]]
    assert call_keys == ["terms", "search", "vision", "image"]
    assert "画面建议：芯片产线" in data["calls"][0]["prompt"]
    assert "视觉审核" in data["calls"][2]["label"]
    assert data["calls"][2]["kind"] == "vision"
    assert "写实新闻摄影风格" in data["calls"][3]["prompt"]

    off = _preview(client, pid, "illustrate", {"verify": False, "fallback": False})
    assert [c["key"] for c in off["calls"]] == ["terms", "search"]
    assert any("未开启视觉审核" in n for n in off["notes"])
    assert any("未开启自动生成示意图" in n for n in off["notes"])

    custom = _preview(client, pid, "illustrate", {"query": "芯片 工厂", "generate": True})
    assert [c["key"] for c in custom["calls"]] == ["image"]
    assert any("自定义检索词" in n for n in custom["notes"])


def test_illustrate_preview_missing_article_is_not_ready(client: TestClient) -> None:
    p = create_project(client)
    data = _preview(client, p["id"], "illustrate")
    assert data["ready"] is False
    assert data["calls"] == []
    assert any("缺少输入：正文" in w for w in data["warnings"])


def test_layout_preview_is_deterministic(client: TestClient, register: Any) -> None:
    pid = _seed(client, register, with_illustrations=True)
    data = _preview(
        client,
        pid,
        "layout",
        {"options": {"theme": "night", "showContents": True, "showFollow": True}},
    )
    assert data["calls"] == []
    assert data["ready"] is True
    inputs = {i["key"]: i for i in data["inputs"]}
    assert inputs["article"]["present"] is True
    assert inputs["illustrations"]["summary"] == "1 节已选图"
    assert inputs["options"]["value"]["theme"] == "night"
    assert inputs["options"]["value"]["showFollow"] is True
    assert any("目录仅在" in w for w in data["warnings"])
    assert "markdown" in [o["key"] for o in data["outputs"]]


def test_layout_preview_missing_article_is_not_ready(client: TestClient) -> None:
    p = create_project(client)
    data = _preview(client, p["id"], "layout")
    assert data["ready"] is False
    assert any("缺少输入：正文" in w for w in data["warnings"])
    assert data["calls"] == []


def test_cover_preview_shows_brief_and_image_prompt(client: TestClient, register: Any) -> None:
    pid = _seed(client, register, with_illustrations=True)
    data = _preview(
        client,
        pid,
        "cover",
        {"options": {"style": "tech", "count": 3, "size": "1024x1024", "extra": "冷色调"}},
    )
    calls = {c["key"]: c for c in data["calls"]}
    assert calls["brief"]["role"] == "outline"
    assert "期望风格：科技质感" in calls["brief"]["prompt"]
    assert "额外要求：冷色调" in calls["brief"]["prompt"]
    assert "## 价格战怎么打起来的" in calls["brief"]["prompt"]
    assert calls["image"]["kind"] == "image"
    assert calls["image"]["size"] == "1024x1024"
    assert "参考图提供的是文章中的真实画面素材" in calls["image"]["prompt"]
    assert "科技感视觉大片" in calls["image"]["prompt"]
    assert "请围绕文章里的公司、人物、工具和具体事件构思封面画面" in calls["brief"]["prompt"]
    options = {i["key"]: i for i in data["inputs"]}["options"]
    assert options["value"]["count"] == 3
    assert data["params"]["count"] == 3
    assert "3 次" in calls["image"]["note"]
    assert "附带 1 张参考图" in calls["image"]["note"]


def test_cover_preview_auto_style_by_genre(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    data = _preview(client, pid, "cover", {"options": {}})
    calls = {c["key"]: c for c in data["calls"]}
    assert "封面风格：根据文章体裁自动选择" in calls["brief"]["prompt"]
    assert "photo（写实摄影" in calls["brief"]["prompt"]
    assert "style" in [o["key"] for o in calls["brief"]["outputFields"]]
    assert any("按文章体裁自动匹配" in w for w in data["warnings"])
    options = {i["key"]: i for i in data["inputs"]}["options"]
    assert options["value"]["style"] == "auto"
    assert data["params"]["style"] == "auto"


def test_cover_preview_unknown_style_warns(client: TestClient, register: Any) -> None:
    pid = _seed(client, register)
    data = _preview(client, pid, "cover", {"options": {"style": "unknown"}})
    assert any("未知封面风格" in w for w in data["warnings"])
    assert any("没有选中的真实原图" in w for w in data["warnings"])
    assert data["params"]["count"] == 2
