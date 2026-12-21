"""同步接口测试：保存大纲、排版、换图、选封面、导出与预览。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from tests.conftest import create_project, wait_job

ARTICLE: dict[str, Any] = {
    "title": "标题",
    "subtitle": "副标题",
    "words": 20,
    "markdown": "## 一\n\n正文内容。",
    "sections": [
        {"id": "s1", "heading": "一", "markdown": "## 一\n\n正文内容。", "sourceIndexes": [0]}
    ],
}

ILLUSTRATIONS: dict[str, Any] = {
    "sections": [
        {
            "sectionId": "s1",
            "heading": "一",
            "chosenId": "img1",
            "candidates": [
                {
                    "id": "img1",
                    "kind": "original",
                    "imageUrl": "https://img/a.jpg",
                    "caption": "图注",
                    "credit": {"text": "图片来源：x", "url": "https://x"},
                },
                {
                    "id": "img2",
                    "kind": "original",
                    "imageUrl": "https://img/b.jpg",
                    "caption": "图注2",
                    "credit": {"text": "图片来源：y", "url": ""},
                },
            ],
        }
    ]
}

COVER: dict[str, Any] = {
    "chosenId": "cv0",
    "variants": [
        {"id": "cv0", "imageUrl": "https://img/cover.jpg"},
        {"id": "cv1", "imageUrl": "https://img/cover2.jpg"},
    ],
}

RESEARCH: dict[str, Any] = {
    "sources": [{"title": "来源", "url": "https://s/1", "site": "s.com", "date": "2026-01-01"}],
    "digest": None,
}

OUTLINE: dict[str, Any] = {"title": "标题", "sections": []}


def run_step(
    client: TestClient,
    register: Any,
    project_id: str,
    step: str,
    result: Any,
    params: dict[str, Any] | None = None,
) -> str:
    async def handler(ctx: Any) -> Any:
        return result

    register(step, handler)
    res = client.post(f"/api/projects/{project_id}/steps/{step}", json=params or {})
    assert res.status_code == 202, res.text
    job_id = res.json()["job_id"]
    wait_job(client, job_id, ("succeeded",))
    return job_id


def seed(
    client: TestClient,
    register: Any,
    *,
    with_illustrations: bool = True,
    with_cover: bool = True,
) -> str:
    p = create_project(client)
    pid = p["id"]
    run_step(client, register, pid, "research", RESEARCH)
    run_step(client, register, pid, "outline", OUTLINE)
    run_step(client, register, pid, "content", ARTICLE)
    if with_illustrations:
        run_step(client, register, pid, "illustrate", ILLUSTRATIONS)
    if with_cover:
        run_step(client, register, pid, "cover", COVER)
    return pid


def test_put_outline_normalizes_and_invalidates_downstream(
    client: TestClient, register: Any
) -> None:
    p = create_project(client)
    run_step(client, register, p["id"], "research", RESEARCH)
    run_step(client, register, p["id"], "outline", {"title": "旧大纲", "sections": []})
    run_step(client, register, p["id"], "content", ARTICLE)
    detail = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert detail["article"] is not None
    assert detail["step"] == 3

    res = client.put(
        f"/api/projects/{p['id']}/outline",
        json={
            "outline": {
                "title": " 新大纲 ",
                "sections": [
                    {
                        "heading": " 第一章 ",
                        "points": ["a"],
                        "sourceIndexes": ["0", "bad"],
                        "wordBudget": "500",
                    }
                ],
            }
        },
    )
    assert res.status_code == 200
    proj = res.json()["project"]
    assert proj["outline"] == {
        "title": "新大纲",
        "subtitle": "",
        "angle": "",
        "audience": "",
        "tone": "",
        "targetWords": 500,
        "sections": [
            {
                "id": "s1",
                "heading": "第一章",
                "summary": "",
                "points": ["a"],
                "sourceIndexes": [0],
                "imageHint": "",
                "wordBudget": 500,
            }
        ],
    }
    assert proj["article"] is None
    assert proj["research"] is not None
    assert proj["step"] == 2


def test_put_outline_rejects_empty(client: TestClient) -> None:
    p = create_project(client)
    res = client.put(f"/api/projects/{p['id']}/outline", json={"outline": {"sections": []}})
    assert res.status_code == 400
    assert res.json()["error"] == {
        "code": "bad_request",
        "message": "大纲至少需要一个章节",
    }


def test_layout_requires_article(client: TestClient) -> None:
    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/layout", json={})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "请先生成正文"


def test_layout_renders_with_cover_and_keeps_cover(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    res = client.post(
        f"/api/projects/{pid}/layout",
        json={"options": {"theme": "paper", "showSources": True}},
    )
    assert res.status_code == 200
    proj = res.json()["project"]
    lay = proj["layout"]
    assert lay["theme"] == "paper"
    assert lay["imageCount"] == 1
    assert lay["words"] == 20
    assert lay["markdown"].startswith("![封面](https://img/cover.jpg)\n\n# 标题\n\n> 副标题")
    assert '<img class="cover" src="https://img/cover.jpg" alt="封面">' in lay["html"]
    assert "--bg:#faf7f0" in lay["html"]
    assert "https://img/a.jpg" in lay["markdown"]
    assert "## 参考资料" in lay["markdown"]
    assert "[来源](https://s/1) — s.com，2026-01-01" in lay["markdown"]
    assert proj["cover"] == COVER  # 排版不清封面
    assert proj["step"] == 6


def test_layout_without_illustrations_or_cover(client: TestClient, register: Any) -> None:
    pid = seed(client, register, with_illustrations=False, with_cover=False)
    res = client.post(f"/api/projects/{pid}/layout", json={"options": {"theme": "night"}})
    assert res.status_code == 200
    lay = res.json()["project"]["layout"]
    assert lay["imageCount"] == 0
    assert '<img class="cover"' not in lay["html"]
    assert "--bg:#15171c" in lay["html"]
    # 不传 body 也能排版
    res2 = client.post(f"/api/projects/{pid}/layout")
    assert res2.status_code == 200
    assert res2.json()["project"]["layout"]["theme"] == "clean"


def test_choose_illustration_clears_layout_keeps_cover(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    assert client.post(f"/api/projects/{pid}/layout", json={}).status_code == 200

    res = client.put(f"/api/projects/{pid}/illustrate/s1/choose", json={"candidateId": "img2"})
    assert res.status_code == 200
    proj = res.json()["project"]
    assert proj["illustrations"]["sections"][0]["chosenId"] == "img2"
    assert proj["layout"] is None
    assert proj["cover"] == COVER

    # 不存在的章节 → 404
    res = client.put(f"/api/projects/{pid}/illustrate/nope/choose", json={"candidateId": "img1"})
    assert res.status_code == 404
    assert res.json()["error"]["message"] == "章节不存在"

    # 清空选择
    res = client.put(f"/api/projects/{pid}/illustrate/s1/choose", json={})
    assert res.json()["project"]["illustrations"]["sections"][0]["chosenId"] is None


def test_choose_illustration_without_illustrations(client: TestClient) -> None:
    p = create_project(client)
    res = client.put(f"/api/projects/{p['id']}/illustrate/s1/choose", json={"candidateId": "x"})
    assert res.status_code == 404


def test_choose_cover_updates_cover_and_recomputes_layout(
    client: TestClient, register: Any
) -> None:
    pid = seed(client, register)
    client.post(f"/api/projects/{pid}/layout", json={"options": {"theme": "night"}})

    res = client.put(f"/api/projects/{pid}/cover/choose", json={"variantId": "cv1"})
    assert res.status_code == 200
    proj = res.json()["project"]
    assert proj["cover"]["chosenId"] == "cv1"
    assert proj["layout"]["theme"] == "night"
    assert "cover2.jpg" in proj["layout"]["html"]
    assert "cover.jpg" not in proj["layout"]["html"]
    assert proj["layout"]["markdown"].startswith("![封面](https://img/cover2.jpg)")


def test_choose_cover_without_cover_or_layout(client: TestClient, register: Any) -> None:
    p = create_project(client)
    res = client.put(f"/api/projects/{p['id']}/cover/choose", json={"variantId": "cv0"})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "还没有封面"

    pid = seed(client, register)
    res = client.put(f"/api/projects/{pid}/cover/choose", json={})
    assert res.status_code == 200
    proj = res.json()["project"]
    assert proj["cover"]["chosenId"] is None
    assert proj["layout"] is None  # 还没排版，不触发重排


def test_export_and_preview(client: TestClient, register: Any) -> None:
    p = create_project(client)
    pid = p["id"]
    for path in ("export.html", "export.md", "preview"):
        res = client.get(f"/api/projects/{pid}/{path}")
        assert res.status_code == 400
        assert res.json()["error"]["message"] == "请先排版"

    run_step(client, register, pid, "outline", {"title": "我的 文章", "sections": []})
    run_step(client, register, pid, "content", ARTICLE)
    client.post(f"/api/projects/{pid}/layout", json={})

    res = client.get(f"/api/projects/{pid}/export.html")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert (
        res.headers["content-disposition"]
        == 'attachment; filename="%E6%88%91%E7%9A%84%20%E6%96%87%E7%AB%A0.html"'
    )
    assert "<html" in res.text

    res = client.get(f"/api/projects/{pid}/export.md")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/markdown")
    assert (
        'filename="%E6%88%91%E7%9A%84%20%E6%96%87%E7%AB%A0.md"'
        in res.headers["content-disposition"]
    )
    assert res.text.startswith("# 我的 文章" if False else "# 标题")

    res = client.get(f"/api/projects/{pid}/preview")
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/html")
    assert "<!doctype html>" in res.text


def test_export_falls_back_to_topic_when_no_outline(client: TestClient, register: Any) -> None:
    p = create_project(client, topic="Only Topic")
    run_step(client, register, p["id"], "outline", {"title": "", "sections": []})
    run_step(client, register, p["id"], "content", ARTICLE)
    client.post(f"/api/projects/{p['id']}/layout", json={})
    res = client.get(f"/api/projects/{p['id']}/export.md")
    assert res.status_code == 200
    assert 'filename="Only%20Topic.md"' in res.headers["content-disposition"]


def test_pipeline_endpoints_unknown_project_404(client: TestClient) -> None:
    assert client.post("/api/projects/nope/layout", json={}).status_code == 404
    assert client.put("/api/projects/nope/outline", json={}).status_code == 404
    assert client.put("/api/projects/nope/illustrate/s1/choose", json={}).status_code == 404
    assert client.put("/api/projects/nope/cover/choose", json={}).status_code == 404
    assert client.get("/api/projects/nope/preview").status_code == 404
    assert client.get("/api/projects/nope/export.md").status_code == 404
    assert client.get("/api/projects/nope/export.html").status_code == 404
