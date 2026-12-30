"""同步接口测试：保存大纲、排版、换图、选封面、导出与预览。"""

from __future__ import annotations

from io import BytesIO
from pathlib import Path
from typing import Any
from unittest.mock import patch

from fastapi.testclient import TestClient
from PIL import Image

from app.pipeline.layout import run_layout
from app.providers.llm import LLMError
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


def test_brief_preview_llm_error_returns_502(client: TestClient, monkeypatch: Any) -> None:
    from app.api import pipeline as pipeline_api

    async def fail(topic: str, notes: str) -> dict[str, str]:
        raise LLMError('角色 "outline"（openai）缺少 API Key')

    monkeypatch.setattr(pipeline_api, "preview_brief", fail)
    p = create_project(client)
    res = client.post(f"/api/projects/{p['id']}/brief/preview", json={"topic": "测试"})
    assert res.status_code == 502
    assert res.json()["error"] == {
        "code": "llm_error",
        "message": '角色 "outline"（openai）缺少 API Key',
    }


def test_brief_preserves_existing_article(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    url = f"/api/projects/{pid}/brief"
    assert client.put(url, json={"theme": " "}).status_code == 400
    project = client.put(url, json={"theme": "AI行业变化"}).json()["project"]
    assert project["research"]["brief"]["theme"] == "AI行业变化"
    assert project["article"] == ARTICLE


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
        "articleType": "explainer",
        "title": "新大纲",
        "titleCandidates": [],
        "subtitle": "",
        "endingQuestion": "",
        "angle": "",
        "audience": "",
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


def test_upload_illustration(client: TestClient, register: Any, tmp_path: Path) -> None:
    pid = seed(client, register, with_illustrations=False)
    base = f"/api/projects/{pid}"
    upload = f"{base}/illustrate/s1/upload"
    client.post(f"{base}/layout", json={}).raise_for_status()
    assert client.post(upload, content=b"invalid").status_code == 400
    buffer = BytesIO()
    Image.new("RGB", (80, 60)).save(buffer, "PNG")
    (tmp_path / "assets").mkdir()
    with patch("app.api.pipeline.get_settings") as settings:
        settings.return_value.data_dir = tmp_path
        response = client.post(upload, content=buffer.getvalue())
    response.raise_for_status()
    project = response.json()["project"]
    section = project["illustrations"]["sections"][0]
    image = section["candidates"][0]
    assert image["id"] == section["chosenId"] and image["kind"] == "uploaded"
    assert (tmp_path / image["imageUrl"].lstrip("/")).read_bytes() == buffer.getvalue()
    assert not project.get("layout") and project["cover"]
    layout = client.post(f"{base}/layout", json={}).json()["project"]["layout"]
    assert image["imageUrl"] in layout["html"] and image["imageUrl"] in layout["markdown"]


def test_export_html_is_wechat_compatible(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    base = f"/api/projects/{pid}"
    client.post(
        f"{base}/layout",
        json={
            "options": {
                "theme": "qinglan",
                "showContents": True,
                "showCredits": True,
                "showSources": True,
                "showFollow": True,
            }
        },
    ).raise_for_status()

    html = client.get(f"{base}/export.html").text

    assert "<style" not in html
    assert "class=" not in html
    assert "var(--" not in html
    assert "color-mix" not in html
    assert "display:flex" not in html
    assert "display:grid" not in html
    assert "data-number" not in html
    assert "<h1" not in html and "<h2" not in html
    # 标题由公众号编辑器单独填写，正文片段不带文章标题（head 的 <title> 保留）
    assert ">标题</section>" not in html
    assert "副标题" in html
    assert "<figure" not in html and "<figcaption" not in html
    assert "参考资料" in html and "关注公众号" in html
    # 预览仍使用带 <style> 的主题 HTML
    preview = client.get(f"{base}/preview").text
    assert "<style>" in preview and 'class="cover"' in preview


def test_export_embeds_local_assets(
    client: TestClient, register: Any, tmp_path: Path
) -> None:
    pid = seed(client, register, with_illustrations=False)
    base = f"/api/projects/{pid}"
    buffer = BytesIO()
    Image.new("RGB", (80, 60)).save(buffer, "PNG")
    (tmp_path / "assets").mkdir()
    with patch("app.api.pipeline.get_settings") as settings:
        settings.return_value.data_dir = tmp_path
        upload = client.post(f"{base}/illustrate/s1/upload", content=buffer.getvalue())
        upload.raise_for_status()
        image_url = upload.json()["project"]["illustrations"]["sections"][0]["candidates"][0]["imageUrl"]
        assert image_url.startswith("/assets/")
        client.post(f"{base}/layout", json={}).raise_for_status()

        html = client.get(f"{base}/export.html").text
        markdown = client.get(f"{base}/export.md").text
        preview = client.get(f"{base}/preview").text

    assert "data:image/png;base64," in html
    assert f'src="{image_url}"' not in html
    assert "data:image/png;base64," in markdown
    assert f"]({image_url})" not in markdown
    # 预览仍走服务端静态资源，无需内联
    assert f'src="{image_url}"' in preview


def test_layout_qinglan_theme(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    res = client.post(f"/api/projects/{pid}/layout", json={"options": {"theme": "qinglan"}})
    assert res.status_code == 200
    proj = res.json()["project"]
    lay = proj["layout"]
    assert lay["theme"] == "qinglan"
    html = lay["html"]
    assert "--bg:#FFFFFF" in html
    assert "--fg:#333333" in html
    assert "--ac:#287D9C" in html
    assert "--sub:#64748B" in html
    assert "--gold:#B59A68" in html
    assert "--line:#DCE8ED" in html
    assert "--soft:#F0F7FA" in html
    assert "--head:#263746" in html
    assert "max-width:677px" in html
    assert "letter-spacing:.5px" in html
    assert "line-height:1.85" in html
    assert "https://img/a.jpg" in lay["markdown"]


def test_contents_and_source_visibility() -> None:
    article = {
        **ARTICLE,
        "intro": "开场白 [0]。",
        "sections": [
            {"markdown": "## 一\n\n正文 [0][1]。补充[2, 3]。"},
            {"markdown": "## 二\n\n[4](https://example.org) 和 `data[5]`"},
        ],
    }
    hidden = run_layout(article, ILLUSTRATIONS, RESEARCH, options={"theme": "qinglan"})
    for key in ("showContents", "showSources", "showCredits", "showFollow"):
        assert hidden["options"][key] is False
    assert "节 · 约" not in hidden["html"]
    for output in (hidden["html"], hidden["markdown"]):
        assert "正文。补充。" in output
        assert "参考资料" not in output and "本文看点" not in output
        assert "https://example.org" in output and "data[5]" in output
    assert 'data-number="02"' in hidden["html"]
    assert hidden["markdown"].index("开场白。") < hidden["markdown"].index("## 一")
    for theme in ("clean", "qinglan"):
        options = {"theme": theme, "showContents": True, "showSources": True}
        shown = run_layout(article, research=RESEARCH, options=options)
        assert "条参考资料" not in shown["html"] and "节 · 约" not in shown["html"]
        assert "本文看点" in shown["html"] and "（据 s.com）" in shown["html"]
        assert "[0][1]" not in shown["html"] and "[0][1]" not in shown["markdown"]
        assert shown["html"].index("开场白（据 s.com）。") < shown["html"].index("本文看点")
        assert "参考资料" in shown["markdown"]


def test_follow_footer_survives_cover_choice(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    base = f"/api/projects/{pid}"
    options = {"theme": "qinglan", "showFollow": True}
    client.post(f"{base}/layout", json={"options": options}).raise_for_status()
    result = client.put(f"{base}/cover/choose", json={"variantId": "cv1"})
    assert result.json()["project"]["layout"]["options"]["showFollow"] is True
    for path in ("preview", "export.html", "export.md"):
        text = client.get(f"{base}/{path}").text
        assert text.count("关注公众号") == 1
        if path != "export.md":
            assert text.index(">END<") < text.index("关注公众号")
    layout = client.post(f"{base}/layout", json={}).json()["project"]["layout"]
    assert "关注公众号" not in layout["html"] + layout["markdown"]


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


def test_lock_illustration_keeps_layout(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    url = f"/api/projects/{pid}/illustrate/s1/choose"
    assert client.post(f"/api/projects/{pid}/layout", json={}).status_code == 200
    project = client.put(url, json={"locked": True}).json()["project"]
    assert project["layout"] and project["illustrations"]["sections"][0]["locked"]
    assert client.put(url, json={"candidateId": "img2"}).status_code == 400
    assert client.put(url, json={"locked": False}).status_code == 200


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


def test_choose_gallery_image_adds_research_image_to_candidates(
    client: TestClient, register: Any
) -> None:
    research = {
        **RESEARCH,
        "images": [
            {
                "id": "research-1",
                "imageUrl": "/assets/research-1.jpg",
                "pageUrl": "https://example.com/a",
                "pageTitle": "资料图一",
                "siteName": "example.com",
                "width": 1200,
                "height": 800,
                "sourceIndex": 0,
            },
            {
                "id": "research-2",
                "imageUrl": "/assets/research-2.jpg",
                "pageUrl": "https://example.com/b",
                "pageTitle": "资料图二",
            },
        ],
    }
    p = create_project(client)
    pid = p["id"]
    run_step(client, register, pid, "research", research)
    run_step(client, register, pid, "outline", OUTLINE)
    run_step(client, register, pid, "content", ARTICLE)
    run_step(client, register, pid, "illustrate", ILLUSTRATIONS)
    client.post(f"/api/projects/{pid}/layout", json={}).raise_for_status()

    url = f"/api/projects/{pid}/illustrate/s1/gallery"
    res = client.put(url, json={"imageUrl": "/assets/research-2.jpg"})
    assert res.status_code == 200
    project = res.json()["project"]
    section = project["illustrations"]["sections"][0]
    picked = next(c for c in section["candidates"] if c["imageUrl"] == "/assets/research-2.jpg")
    assert section["chosenId"] == picked["id"]
    assert picked["kind"] == "original"
    assert picked["caption"] == "资料图二"
    assert picked["pageUrl"] == "https://example.com/b"
    assert project["layout"] is None

    # 再次选择同一张不会重复加入候选
    again = client.put(url, json={"imageUrl": "/assets/research-2.jpg"}).json()["project"]
    images = [c for c in again["illustrations"]["sections"][0]["candidates"] if c["imageUrl"] == "/assets/research-2.jpg"]
    assert len(images) == 1

    assert client.put(url, json={"imageUrl": "/assets/missing.jpg"}).status_code == 404
    assert client.put(f"/api/projects/{pid}/illustrate/nope/gallery", json={"imageUrl": "/assets/research-1.jpg"}).status_code == 404
    locked = client.put(f"/api/projects/{pid}/illustrate/s1/choose", json={"locked": True})
    assert locked.status_code == 200
    assert client.put(url, json={"imageUrl": "/assets/research-1.jpg"}).status_code == 400


def test_choose_gallery_image_without_illustrations(client: TestClient) -> None:
    p = create_project(client)
    res = client.put(f"/api/projects/{p['id']}/illustrate/s1/gallery", json={"imageUrl": "/assets/a.jpg"})
    assert res.status_code == 404


def test_update_illustration_caption(client: TestClient, register: Any) -> None:
    pid = seed(client, register)
    base = f"/api/projects/{pid}/illustrate/s1/caption"
    assert client.post(f"/api/projects/{pid}/layout", json={}).status_code == 200

    res = client.put(base, json={"candidateId": "img1", "caption": " 新的准确图注 "})
    assert res.status_code == 200
    project = res.json()["project"]
    section = project["illustrations"]["sections"][0]
    assert section["candidates"][0]["caption"] == "新的准确图注"
    assert project["layout"] is None
    assert project["cover"] == COVER

    # 锁定配图后仍可修正图注
    client.put(f"/api/projects/{pid}/illustrate/s1/choose", json={"locked": True}).raise_for_status()
    res = client.put(base, json={"candidateId": "img1", "caption": "锁定后修正"})
    assert res.status_code == 200
    assert res.json()["project"]["illustrations"]["sections"][0]["candidates"][0]["caption"] == "锁定后修正"

    assert client.put(base, json={"candidateId": "nope", "caption": "x"}).status_code == 404
    assert (
        client.put(
            f"/api/projects/{pid}/illustrate/nope/caption",
            json={"candidateId": "img1", "caption": "x"},
        ).status_code
        == 404
    )


def test_update_illustration_caption_without_illustrations(client: TestClient) -> None:
    p = create_project(client)
    res = client.put(
        f"/api/projects/{p['id']}/illustrate/s1/caption",
        json={"candidateId": "img1", "caption": "x"},
    )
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


def test_put_article_updates_sections_and_invalidates_downstream(
    client: TestClient, register: Any
) -> None:
    p = create_project(client)
    run_step(client, register, p["id"], "research", RESEARCH)
    run_step(client, register, p["id"], "outline", OUTLINE)
    run_step(
        client,
        register,
        p["id"],
        "content",
        {
            **ARTICLE,
            "sections": [
                {
                    "id": "s1",
                    "heading": "一",
                    "markdown": "## 一\n\n旧正文内容。",
                    "words": 6,
                    "imageHint": "机房",
                    "sourceIndexes": [0],
                },
                {"id": "s2", "heading": "二", "markdown": "## 二\n\n第二节。", "words": 4},
            ],
        },
    )
    run_step(client, register, p["id"], "illustrate", ILLUSTRATIONS)
    run_step(client, register, p["id"], "cover", COVER)
    client.post(f"/api/projects/{p['id']}/layout", json={})

    res = client.put(
        f"/api/projects/{p['id']}/article",
        json={
            "article": {
                "sections": [
                    {"id": "s1", "markdown": "## 新标题\n\n改过的正文 hello world。"},
                    {"id": "s2", "markdown": "## 二\r\n\r\n第二节也改了。 "},
                ]
            }
        },
    )
    assert res.status_code == 200, res.text
    proj = res.json()["project"]
    art = proj["article"]
    assert art["sections"][0]["heading"] == "新标题"
    assert art["sections"][0]["markdown"] == "## 新标题\n\n改过的正文 hello world。"
    assert art["sections"][0]["words"] == 10  # 标题 3 + 正文 5 个汉字 + hello world 2 个词
    assert art["sections"][0]["imageHint"] == "机房"
    assert art["sections"][0]["sourceIndexes"] == [0]
    assert art["sections"][1]["markdown"] == "## 二\n\n第二节也改了。"
    assert art["markdown"] == "\n\n".join(s["markdown"] for s in art["sections"])
    assert art["words"] == sum(s["words"] for s in art["sections"])
    # 正文变了，下游产物全部失效
    assert proj["illustrations"] is None
    assert proj["layout"] is None
    assert proj["cover"] is None
    assert proj["research"] is not None
    assert proj["outline"] is not None
    assert proj["step"] == 3


def test_put_article_validation_errors(client: TestClient, register: Any) -> None:
    p = create_project(client)
    url = f"/api/projects/{p['id']}/article"
    res = client.put(url, json={"article": {"sections": [{"id": "s1", "markdown": "x"}]}})
    assert res.status_code == 400
    assert res.json()["error"]["message"] == "还没有正文"

    run_step(client, register, p["id"], "research", RESEARCH)
    run_step(client, register, p["id"], "outline", OUTLINE)
    run_step(client, register, p["id"], "content", ARTICLE)
    cases = [
        ({"article": {}}, "正文不能为空"),
        ({"article": {"sections": []}}, "正文不能为空"),
        ({"article": {"sections": [{"id": "s1", "markdown": "   "}]}}, "章节内容不能为空"),
        ({"article": {"sections": [{"id": "s1", "markdown": 123}]}}, "章节内容必须是文本"),
        ({"article": {"sections": ["bad"]}}, "章节格式不正确"),
        (
            {
                "article": {
                    "sections": [{"id": "s1", "markdown": "a"}, {"id": "s1", "markdown": "b"}]
                }
            },
            "章节 id 重复：s1",
        ),
        (
            {
                "article": {
                    "sections": [{"id": "s1", "markdown": "a"}, {"id": "sx", "markdown": "b"}]
                }
            },
            "未知章节：sx",
        ),
        ({"article": {"sections": [{"id": "sx", "markdown": "a"}]}}, "未知章节：sx"),
    ]
    for body, message in cases:
        res = client.put(url, json=body)
        assert res.status_code == 400, body
        assert res.json()["error"]["message"] == message

    assert client.put("/api/projects/nope/article", json={"article": {}}).status_code == 404
