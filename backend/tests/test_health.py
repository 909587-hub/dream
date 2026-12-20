from fastapi.testclient import TestClient

from app.main import app


def test_health_shape():
    with TestClient(app) as client:
        res = client.get("/api/health")
    assert res.status_code == 200
    body = res.json()

    roles = {r["role"] for r in body["roles"]}
    assert roles == {"research", "outline", "writer", "vision", "image"}
    for r in body["roles"]:
        assert {"role", "label", "provider", "model", "ready", "reason"} <= set(r)

    assert [t["key"] for t in body["themes"]] == ["clean", "paper", "night"]
    assert [s["key"] for s in body["coverStyles"]] == ["photo", "editorial", "tech", "minimal"]

    assert body["imagePolicy"]["minWidth"] == 480
    assert body["imagePolicy"]["candidatesPerSection"] == 6

    search = {s["provider"]: s for s in body["search"]}
    assert "ark" in search and "mock" in search
    assert search["mock"]["ready"] is True and search["mock"]["degraded"] is True
    assert "degraded" in search["ark"]


def test_root_without_frontend_build_returns_api_info():
    with TestClient(app) as client:
        res = client.get("/")
    # 阶段 0 前端未 build 时，根路径给出 API 信息；build 后由 StaticFiles 托管
    if res.headers["content-type"].startswith("application/json"):
        assert res.json()["health"] == "/api/health"
