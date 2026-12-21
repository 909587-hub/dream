from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.main import SPAStaticFiles


def test_spa_static_fallback(tmp_path: Path) -> None:
    (tmp_path / "index.html").write_text("<html>spa</html>", encoding="utf-8")
    static = tmp_path / "static"
    static.mkdir()
    (static / "app.js").write_text("console.log(1)", encoding="utf-8")

    app = FastAPI()
    app.mount("/", SPAStaticFiles(directory=tmp_path, html=True), name="frontend")
    client = TestClient(app)

    assert client.get("/").text == "<html>spa</html>"
    assert client.get("/static/app.js").text == "console.log(1)"
    # history 路由回退到 index.html
    res = client.get("/projects/abc")
    assert res.status_code == 200
    assert res.text == "<html>spa</html>"
    # 缺失的静态文件不回退
    assert client.get("/static/missing.js").status_code == 404
    # 未知 API 不回退
    assert client.get("/api/nope").status_code == 404
