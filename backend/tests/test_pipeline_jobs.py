"""六步 handler 的端到端测试（monkeypatch 掉流水线实现，不触网）。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.pipeline import handlers as handlers_mod
from app.workers.registry import registered_steps
from tests.conftest import create_project, parse_sse, wait_job


def seed_outline(client: TestClient, register: Any, pid: str) -> None:
    async def outline_handler(ctx: Any) -> dict:
        return {"title": "T", "sections": []}

    register("outline", outline_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{pid}/steps/outline", json={}).json()["job_id"],
        ("succeeded",),
    )


def test_default_handlers_registered() -> None:
    assert {"research", "outline", "content", "illustrate", "cover"} <= registered_steps()


def test_handler_research_passes_topic_notes_and_progress(
    client: TestClient, monkeypatch: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_research(topic: str, notes: str = "", on_progress: Any = None) -> dict:
        called["topic"] = topic
        called["notes"] = notes
        await on_progress({"stage": "angles", "message": "拆角度"})
        return {"topic": topic, "sources": [], "digest": None, "degraded": True, "note": ""}

    monkeypatch.setattr(handlers_mod.research_pipeline, "run_research", fake_run_research)

    res = client.post("/api/projects", json={"topic": "AI 芯片", "notes": "偏技术"})
    pid = res.json()["project"]["id"]
    job_id = client.post(f"/api/projects/{pid}/steps/research", json={}).json()["job_id"]
    job = wait_job(client, job_id, ("succeeded",))
    assert job["result"] == {"artifactVersion": 1}

    assert called == {"topic": "AI 芯片", "notes": "偏技术"}
    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert [e["event"] for e in events] == ["progress", "done"]
    assert events[0]["data"] == {"stage": "angles", "message": "拆角度"}

    detail = client.get(f"/api/projects/{pid}").json()["project"]
    assert detail["research"]["topic"] == "AI 芯片"
    assert detail["step"] == 1


def test_handler_outline_emits_progress_and_uses_requirements(
    client: TestClient, monkeypatch: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_outline(topic: str, research: Any, requirements: Any) -> dict:
        called.update(topic=topic, research=research, requirements=requirements)
        return {"title": "大纲标题", "sections": []}

    monkeypatch.setattr(handlers_mod.outline_pipeline, "run_outline", fake_run_outline)

    res = client.post(
        "/api/projects",
        json={
            "topic": "选题",
            "notes": "聚焦决策",
            "requirements": {"words": 3000, "extra": "多图表"},
        },
    )
    pid = res.json()["project"]["id"]
    job_id = client.post(f"/api/projects/{pid}/steps/outline", json={}).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    assert called == {
        "topic": "选题",
        "research": None,
        "requirements": {"words": 3000, "extra": "多图表", "notes": "聚焦决策"},
    }
    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert [e["event"] for e in events] == ["progress", "done"]
    assert events[0]["data"] == {"stage": "outline", "message": "正在生成大纲…"}
    detail = client.get(f"/api/projects/{pid}").json()["project"]
    assert detail["outline"] == {"title": "大纲标题", "sections": []}


def test_handler_outline_uses_author_override_from_step_params(
    client: TestClient, monkeypatch: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_outline(topic: str, research: Any, requirements: Any) -> dict:
        called.update(requirements=requirements)
        return {"title": "大纲标题", "sections": []}

    monkeypatch.setattr(handlers_mod.outline_pipeline, "run_outline", fake_run_outline)

    old_author = {"name": "旧角色", "style": "旧风格"}
    new_author = {"name": "科技记者", "style": "准确、克制、简洁"}
    p = client.post(
        "/api/projects",
        json={
            "topic": "选题",
            "requirements": {"words": 3000, "author": old_author},
        },
    ).json()["project"]
    job_id = client.post(
        f"/api/projects/{p['id']}/steps/outline", json={"author": new_author}
    ).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    assert called["requirements"]["author"] == new_author
    assert called["requirements"]["words"] == 3000


def test_handler_research_uses_author_override_from_step_params(
    client: TestClient, monkeypatch: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_research(topic: str, notes: str = "", on_progress: Any = None) -> dict:
        called["notes"] = notes
        return {"topic": topic, "sources": [], "digest": None, "degraded": True, "note": ""}

    monkeypatch.setattr(handlers_mod.research_pipeline, "run_research", fake_run_research)

    old_author = {"name": "旧角色", "style": "旧风格"}
    new_author = {"name": "科技记者", "style": "准确、克制、简洁"}
    p = client.post(
        "/api/projects",
        json={"topic": "AI 芯片", "requirements": {"author": old_author}},
    ).json()["project"]
    job_id = client.post(
        f"/api/projects/{p['id']}/steps/research", json={"author": new_author}
    ).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    assert "创作角色：科技记者" in called["notes"]
    assert "语言风格：准确、克制、简洁" in called["notes"]
    assert "旧风格" not in called["notes"]


def test_handler_content_uses_author_override_from_step_params(
    client: TestClient, monkeypatch: Any, register: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_content(outline: Any, research: Any, on_progress: Any = None) -> dict:
        called.update(outline=outline)
        return {"title": outline["title"], "sections": [], "markdown": "", "words": 0}

    monkeypatch.setattr(handlers_mod.content_pipeline, "run_content", fake_run_content)

    old_author = {"name": "旧角色", "style": "旧风格"}
    new_author = {"name": "科技记者", "style": "准确、克制、简洁"}
    p = client.post(
        "/api/projects",
        json={"topic": "合并谈判", "requirements": {"author": old_author}},
    ).json()["project"]

    async def research_handler(ctx: Any) -> dict:
        return {"sources": []}

    async def outline_handler(ctx: Any) -> dict:
        return {"title": "T", "sections": [{"id": "s1", "heading": "H"}]}

    register("research", research_handler)
    register("outline", outline_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"],
        ("succeeded",),
    )
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/outline", json={}).json()["job_id"],
        ("succeeded",),
    )

    job_id = client.post(
        f"/api/projects/{p['id']}/steps/content", json={"author": new_author}
    ).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    context = called["outline"]["authorContext"]
    assert "创作角色：科技记者" in context
    assert "语言风格：准确、克制、简洁" in context
    assert "旧风格" not in context


def test_handler_content_requires_outline(client: TestClient) -> None:
    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/steps/content", json={})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先生成大纲"


def test_handler_content_passes_outline_and_research(
    client: TestClient, monkeypatch: Any, register: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_content(outline: Any, research: Any, on_progress: Any = None) -> dict:
        called.update(outline=outline, research=research)
        return {"title": outline["title"], "sections": [], "markdown": "", "words": 0}

    monkeypatch.setattr(handlers_mod.content_pipeline, "run_content", fake_run_content)

    p = client.post(
        "/api/projects",
        json={"topic": "合并谈判", "notes": "聚焦决策", "requirements": {"extra": "写评论"}},
    ).json()["project"]

    async def research_handler(ctx: Any) -> dict:
        return {"sources": [{"title": "s"}]}

    async def outline_handler(ctx: Any) -> dict:
        return {"title": "T", "sections": [{"id": "s1", "heading": "H"}]}

    register("research", research_handler)
    register("outline", outline_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/research", json={}).json()["job_id"],
        ("succeeded",),
    )
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/outline", json={}).json()["job_id"],
        ("succeeded",),
    )

    job_id = client.post(f"/api/projects/{p['id']}/steps/content", json={}).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))
    assert called["outline"]["title"] == "T"
    assert (
        "原始选题：合并谈判\n选题备注：聚焦决策\n写作要求：写评论"
        in called["outline"]["authorContext"]
    )
    assert called["research"] == {"sources": [{"title": "s"}]}
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["article"]["title"] == "T"


def test_handler_illustrate_requires_article(client: TestClient) -> None:
    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/steps/illustrate", json={})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先生成正文"


def test_handler_illustrate_passes_verify(
    client: TestClient, monkeypatch: Any, register: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_illustrate(
        article: Any,
        outline: Any = None,
        on_progress: Any = None,
        verify: bool = False,
        **kwargs: Any,
    ) -> dict:
        called.update(article=article, outline=outline, verify=verify)
        return {"sections": [], "degraded": False, "note": ""}

    monkeypatch.setattr(handlers_mod.illustrate_pipeline, "run_illustrate", fake_run_illustrate)

    p = create_project(client)

    async def content_handler(ctx: Any) -> dict:
        return {"title": "T", "sections": [{"id": "s1", "heading": "H"}]}

    seed_outline(client, register, p["id"])
    register("content", content_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/content", json={}).json()["job_id"],
        ("succeeded",),
    )

    job_id = client.post(f"/api/projects/{p['id']}/steps/illustrate", json={"verify": True}).json()[
        "job_id"
    ]
    wait_job(client, job_id, ("succeeded",))
    assert called["verify"] is True
    assert called["article"]["title"] == "T"
    assert called["outline"] == {"title": "T", "sections": []}


def test_handler_cover_requires_article(client: TestClient) -> None:
    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/steps/cover", json={})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先生成正文"


def test_handler_cover_regenerates_existing_layout(
    client: TestClient, monkeypatch: Any, register: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_cover(
        article: Any,
        illustrations: Any = None,
        options: Any = None,
        on_progress: Any = None,
        *,
        research: Any = None,
        article_type: Any = "",
    ) -> dict:
        called.update(
            article=article, illustrations=illustrations, options=options, research=research
        )
        await on_progress({"stage": "brief", "message": "提炼创意"})
        return {
            "brief": {},
            "prompt": "p",
            "style": "photo",
            "size": "2048x1152",
            "materials": [],
            "variants": [
                {"id": "cv0", "imageUrl": "https://img/new-cover.png"},
                {"id": "cv1", "imageUrl": "https://img/other.png"},
            ],
            "chosenId": "cv0",
            "error": "",
        }

    monkeypatch.setattr(handlers_mod.cover_pipeline, "run_cover", fake_run_cover)

    p = create_project(client)
    pid = p["id"]

    async def outline_handler(ctx: Any) -> dict:
        return {"title": "标题", "sections": []}

    async def content_handler(ctx: Any) -> dict:
        return {
            "title": "标题",
            "subtitle": "",
            "words": 10,
            "sections": [
                {"id": "s1", "heading": "一", "markdown": "## 一\n\n正文。", "sourceIndexes": []}
            ],
        }

    register("outline", outline_handler)
    register("content", content_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{pid}/steps/outline", json={}).json()["job_id"],
        ("succeeded",),
    )
    wait_job(
        client,
        client.post(f"/api/projects/{pid}/steps/content", json={}).json()["job_id"],
        ("succeeded",),
    )
    assert (
        client.post(f"/api/projects/{pid}/layout", json={"options": {"theme": "paper"}}).status_code
        == 200
    )

    job_id = client.post(
        f"/api/projects/{pid}/steps/cover", json={"options": {"style": "photo"}}
    ).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))

    assert called["options"] == {"style": "photo"}
    assert called["article"]["title"] == "标题"
    assert called["illustrations"] is None

    detail = client.get(f"/api/projects/{pid}").json()["project"]
    assert detail["cover"]["chosenId"] == "cv0"
    assert detail["cover"]["variants"][0]["imageUrl"] == "https://img/new-cover.png"
    lay = detail["layout"]
    assert 'src="https://img/new-cover.png"' in lay["html"]
    assert lay["theme"] == "paper"  # 保留原主题
    assert "--bg:#faf7f0" in lay["html"]

    events = parse_sse(client.get(f"/api/jobs/{job_id}/events").text)
    assert [e["event"] for e in events] == ["progress", "done"]
    assert events[0]["data"] == {"stage": "brief", "message": "提炼创意"}


def test_handler_cover_accepts_flat_params_and_no_layout(
    client: TestClient, monkeypatch: Any, register: Any
) -> None:
    called: dict[str, Any] = {}

    async def fake_run_cover(
        article: Any,
        illustrations: Any = None,
        options: Any = None,
        on_progress: Any = None,
        *,
        research: Any = None,
        article_type: Any = "",
    ) -> dict:
        called["options"] = options
        return {
            "brief": {},
            "prompt": "p",
            "style": "tech",
            "size": "2048x1152",
            "materials": [],
            "variants": [{"id": "cv0", "imageUrl": "https://img/c.png"}],
            "chosenId": "cv0",
            "error": "",
        }

    monkeypatch.setattr(handlers_mod.cover_pipeline, "run_cover", fake_run_cover)

    p = create_project(client)

    async def content_handler(ctx: Any) -> dict:
        return {"title": "T", "subtitle": "", "words": 1, "sections": []}

    seed_outline(client, register, p["id"])
    register("content", content_handler)
    wait_job(
        client,
        client.post(f"/api/projects/{p['id']}/steps/content", json={}).json()["job_id"],
        ("succeeded",),
    )
    job_id = client.post(
        f"/api/projects/{p['id']}/steps/cover", json={"style": "tech", "count": 1}
    ).json()["job_id"]
    wait_job(client, job_id, ("succeeded",))
    assert called["options"] == {"style": "tech", "count": 1}
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["cover"]["chosenId"] == "cv0"
    assert detail["layout"] is None
