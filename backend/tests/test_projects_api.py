from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import create_project


def test_confirm_topic_without_research(client: TestClient):
    project = create_project(client)
    url = f"/api/projects/{project['id']}"
    brief = {"theme": "行业分析"}
    assert client.put(url, json={"requirements": {"brief": brief}}).status_code == 200
    saved = client.get(url).json()["project"]
    assert saved["requirements"]["brief"] == brief and saved["research"] is None
    assert client.get("/api/projects").json()["projects"][0]["topicConfirmed"]


def test_create_list_get_update_delete(client: TestClient):
    p = create_project(client, "  国产 AI 芯片  ")
    assert p["topic"] == "国产 AI 芯片"
    assert p["id"].startswith("p")
    assert p["requirements"] == {"words": 2000, "style": "专业、克制、有信息密度", "extra": ""}
    # 与旧版项目 JSON 保持字段兼容
    for field in ("research", "outline", "article", "illustrations", "layout", "cover"):
        assert p[field] is None
    assert p["step"] == 0

    listed = client.get("/api/projects").json()["projects"]
    assert [x["id"] for x in listed] == [p["id"]]
    assert listed[0]["step"] == 0 and listed[0]["hasCover"] is False

    got = client.get(f"/api/projects/{p['id']}").json()["project"]
    assert got["topic"] == "国产 AI 芯片"

    updated = client.put(
        f"/api/projects/{p['id']}",
        json={"notes": "补充要求", "requirements": {"words": 3000, "style": "轻松", "extra": "x"}},
    ).json()["project"]
    assert updated["notes"] == "补充要求"
    assert updated["requirements"]["words"] == 3000
    assert updated["requirements"]["style"] == "轻松"

    assert client.delete(f"/api/projects/{p['id']}").json() == {"ok": True}
    res = client.get(f"/api/projects/{p['id']}")
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "not_found"


def test_validation_error_envelope(client: TestClient):
    res = client.post("/api/projects", json={"topic": "   "})
    assert res.status_code == 422
    body = res.json()
    assert body["error"]["code"] == "validation_error"
    assert isinstance(body["error"]["details"], list)

    res = client.post("/api/projects", json={"notes": "缺选题"})
    assert res.status_code == 422


def test_requirements_defaults_fill_missing(client: TestClient):
    res = client.post("/api/projects", json={"topic": "t", "requirements": {"style": "轻松"}})
    assert res.status_code == 200
    assert res.json()["project"]["requirements"] == {
        "words": 2000,
        "style": "轻松",
        "extra": "",
    }

    res = client.post("/api/projects", json={"topic": "t2", "requirements": {"words": 0}})
    assert res.status_code == 422
