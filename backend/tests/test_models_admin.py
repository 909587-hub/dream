"""模型管理：服务层校验/落盘 + 接口（全部使用临时 config/.env，不触碰仓库文件）。"""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path
from typing import Any

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from app.errors import BadRequestError, NotFoundError
from app.services.models_admin import ModelAdmin


def _write_config(tmp_path: Path) -> Path:
    cfg: dict[str, Any] = {
        "providers": {
            "ark": {
                "label": "火山方舟",
                "kind": "openai",
                "baseUrl": "https://ark.test/api/v3",
                "apiKeyEnv": "ARK_API_KEY",
            },
            "claude": {
                "label": "Claude",
                "kind": "anthropic",
                "baseUrl": "https://claude.test",
                "apiKeyEnv": "CLAUDE_TEST_KEY",
            },
        },
        "roles": {
            "research": {
                "label": "资料",
                "provider": "ark",
                "model": "m-research",
                "api": "responses",
                "tools": ["web_search"],
                "maxOutputTokens": 8000,
            },
            "writer": {"label": "写作", "provider": "ark", "model": "m-writer", "temperature": 0.7},
            "reviewer": {"label": "评审", "provider": "claude", "model": "m-reviewer"},
        },
        "search": {
            "chain": ["ark", "mock"],
            "providers": {"ark": {"label": "方舟"}, "mock": {"label": "占位"}},
        },
        "imagePolicy": {"minWidth": 480},
        "$comment": "保留我",
    }
    path = tmp_path / "models.json"
    path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return path


@pytest.fixture
def admin(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> ModelAdmin:
    monkeypatch.setenv("ARK_API_KEY", "ark-test-key")
    monkeypatch.delenv("CLAUDE_TEST_KEY", raising=False)
    monkeypatch.delenv("PROVIDER_DEEPSEEK_API_KEY", raising=False)
    return ModelAdmin(_write_config(tmp_path), tmp_path / ".env")


def _raw(admin: ModelAdmin) -> dict[str, Any]:
    return json.loads(admin.config_path.read_text(encoding="utf-8"))


def test_view_lists_roles_and_providers_without_secrets(admin: ModelAdmin) -> None:
    view = admin.view()
    assert [r["name"] for r in view["roles"]] == ["research", "writer", "reviewer"]
    research = view["roles"][0]
    assert research["provider"] == "ark" and research["model"] == "m-research"
    assert research["ready"] is True and research["reason"] == ""
    reviewer = view["roles"][2]
    assert reviewer["ready"] is False and "CLAUDE_TEST_KEY" in reviewer["reason"]

    ark = view["providers"]["ark"]
    assert ark == {
        "name": "ark",
        "label": "火山方舟",
        "kind": "openai",
        "baseUrl": "https://ark.test/api/v3",
        "apiKeyEnv": "ARK_API_KEY",
        "apiKeySet": True,
        "apiKeySource": "env",
    }
    assert view["providers"]["claude"]["apiKeySet"] is False
    assert view["kinds"] == ["openai", "anthropic"]
    assert "ark-test-key" not in json.dumps(view)


def test_update_role_persists_and_keeps_extra_fields(admin: ModelAdmin) -> None:
    admin.update_role("writer", {"provider": "claude", "model": "  claude-x  ", "api": "chat"})
    raw = _raw(admin)
    role = raw["roles"]["writer"]
    assert role["provider"] == "claude"
    assert role["model"] == "claude-x"
    assert role["api"] == "chat"
    assert role["label"] == "写作" and role["temperature"] == 0.7
    assert raw["$comment"] == "保留我"

    # research 未改动的额外字段仍在
    admin.update_role("research", {"model": "m-research-2"})
    assert _raw(admin)["roles"]["research"]["tools"] == ["web_search"]
    assert _raw(admin)["roles"]["research"]["maxOutputTokens"] == 8000


def test_update_role_temperature(admin: ModelAdmin) -> None:
    admin.update_role("writer", {"temperature": 1.2})
    assert _raw(admin)["roles"]["writer"]["temperature"] == 1.2
    admin.update_role("writer", {"temperature": ""})
    assert _raw(admin)["roles"]["writer"]["temperature"] == 1.2


def test_update_role_validation(admin: ModelAdmin) -> None:
    with pytest.raises(NotFoundError, match="未知角色"):
        admin.update_role("nope", {"model": "x"})
    with pytest.raises(BadRequestError, match="模型名不能为空"):
        admin.update_role("writer", {"model": "  "})
    with pytest.raises(BadRequestError, match="未知供应商"):
        admin.update_role("writer", {"provider": "ghost"})
    with pytest.raises(BadRequestError, match="调用方式"):
        admin.update_role("writer", {"api": "grpc"})
    with pytest.raises(BadRequestError, match="temperature"):
        admin.update_role("writer", {"temperature": 3})
    with pytest.raises(BadRequestError, match="temperature"):
        admin.update_role("writer", {"temperature": -0.1})
    with pytest.raises(BadRequestError, match="temperature"):
        admin.update_role("writer", {"temperature": "abc"})
    # 校验失败不应该写入文件
    assert _raw(admin)["roles"]["writer"]["model"] == "m-writer"


def test_save_provider_writes_key_to_env_only(admin: ModelAdmin) -> None:
    admin.save_provider(
        "DeepSeek",
        {
            "label": "深度求索",
            "kind": "openai",
            "baseUrl": "https://ds.test/v1///",
            "apiKey": "sk-deepseek-secret",
        },
    )
    raw = _raw(admin)
    prov = raw["providers"]["deepseek"]
    assert prov == {
        "label": "深度求索",
        "kind": "openai",
        "baseUrl": "https://ds.test/v1",
        "apiKeyEnv": "PROVIDER_DEEPSEEK_API_KEY",
    }
    assert "sk-deepseek-secret" not in admin.config_path.read_text(encoding="utf-8")

    env_text = admin.env_path.read_text(encoding="utf-8")
    assert "PROVIDER_DEEPSEEK_API_KEY=sk-deepseek-secret" in env_text
    assert stat.S_IMODE(admin.env_path.stat().st_mode) == 0o600
    assert os.environ["PROVIDER_DEEPSEEK_API_KEY"] == "sk-deepseek-secret"
    view = admin.view()
    assert view["providers"]["deepseek"]["apiKeySet"] is True
    assert "sk-deepseek-secret" not in json.dumps(view)


def test_save_provider_keeps_existing_key_and_updates_env_line(
    admin: ModelAdmin, monkeypatch: pytest.MonkeyPatch
) -> None:
    admin.env_path.write_text("# 注释\nARK_API_KEY=old\nOTHER=1\n", encoding="utf-8")
    # 不带 apiKey：保持原有密钥不变，只改 label/baseUrl
    admin.save_provider("ark", {"label": "方舟新名字", "baseUrl": "https://ark2.test/api/v3"})
    prov = _raw(admin)["providers"]["ark"]
    assert prov["label"] == "方舟新名字"
    assert prov["baseUrl"] == "https://ark2.test/api/v3"
    assert prov["apiKeyEnv"] == "ARK_API_KEY"
    assert "old" in admin.env_path.read_text(encoding="utf-8")

    # 带 apiKey：覆盖同名行，保留其他行与注释
    admin.save_provider("ark", {"apiKey": "new-key"})
    env_text = admin.env_path.read_text(encoding="utf-8")
    assert "ARK_API_KEY=new-key" in env_text
    assert "old" not in env_text
    assert "# 注释" in env_text and "OTHER=1" in env_text
    assert os.environ["ARK_API_KEY"] == "new-key"
    monkeypatch.setenv("ARK_API_KEY", "ark-test-key")


def test_save_provider_validation(admin: ModelAdmin) -> None:
    with pytest.raises(BadRequestError, match="供应商标识"):
        admin.save_provider("Bad Name", {"baseUrl": "https://x.test"})
    with pytest.raises(BadRequestError, match="供应商标识"):
        admin.save_provider("9lives", {"baseUrl": "https://x.test"})
    with pytest.raises(BadRequestError, match="baseUrl"):
        admin.save_provider("x", {"baseUrl": "ftp://x.test"})
    with pytest.raises(BadRequestError, match="kind"):
        admin.save_provider("x", {"baseUrl": "https://x.test", "kind": "gemini"})
    with pytest.raises(BadRequestError, match="密钥格式"):
        admin.save_provider("x", {"baseUrl": "https://x.test", "apiKey": "bad\nkey"})


def test_delete_provider(admin: ModelAdmin) -> None:
    with pytest.raises(BadRequestError, match="research、writer"):
        admin.delete_provider("ark")
    with pytest.raises(BadRequestError, match="reviewer"):
        admin.delete_provider("claude")
    with pytest.raises(NotFoundError):
        admin.delete_provider("ghost")
    admin.update_role("reviewer", {"provider": "ark", "model": "m-reviewer"})
    admin.delete_provider("claude")
    assert "claude" not in _raw(admin)["providers"]


@respx.mock
async def test_provider_connection(admin: ModelAdmin, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(NotFoundError):
        await admin.test_provider("ghost")

    # 缺密钥
    res = await admin.test_provider("claude")
    assert res == {"ok": False, "error": "缺少密钥（环境变量 CLAUDE_TEST_KEY）"}

    # openai 兼容：GET {baseUrl}/models
    route = respx.get("https://ark.test/api/v3/models").mock(
        return_value=httpx.Response(
            200,
            json={"data": [{"id": "m1"}, {"id": "m2"}, {"name": "m3"}, {}]},
        )
    )
    res = await admin.test_provider("ark")
    assert res["ok"] is True and res["count"] == 3 and res["models"] == ["m1", "m2", "m3"]
    assert route.calls.last.request.headers["authorization"] == "Bearer ark-test-key"

    # anthropic：GET {baseUrl}/v1/models，x-api-key + anthropic-version
    monkeypatch.setenv("CLAUDE_TEST_KEY", "claude-key")
    route = respx.get("https://claude.test/v1/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "claude-a"}]})
    )
    res = await admin.test_provider("claude")
    assert res["ok"] is True and res["models"] == ["claude-a"]
    req = route.calls.last.request
    assert req.headers["x-api-key"] == "claude-key"
    assert req.headers["anthropic-version"] == "2023-06-01"

    # HTTP 错误
    respx.get("https://ark.test/api/v3/models").mock(
        return_value=httpx.Response(401, text="unauthorized")
    )
    res = await admin.test_provider("ark")
    assert res["ok"] is False and res["status"] == 401
    assert "HTTP 401" in res["error"] and "unauthorized" in res["error"]

    # 网络错误
    respx.get("https://ark.test/api/v3/models").mock(side_effect=httpx.ConnectError("boom"))
    res = await admin.test_provider("ark")
    assert res["ok"] is False and res["error"]

    # 缺 baseUrl
    monkeypatch.delenv("CLAUDE_TEST_KEY", raising=False)
    admin.save_provider("empty", {"baseUrl": "https://tmp.test", "apiKey": "k"})
    raw = _raw(admin)
    raw["providers"]["empty"]["baseUrl"] = ""
    admin._save_raw(raw)
    res = await admin.test_provider("empty")
    assert res == {"ok": False, "error": "缺少 baseUrl"}


# ---------- 接口 ----------


@pytest.fixture
def models_client(app: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("ARK_API_KEY", "ark-test-key")
    monkeypatch.delenv("CLAUDE_TEST_KEY", raising=False)
    monkeypatch.delenv("PROVIDER_DEEPSEEK_API_KEY", raising=False)
    app.state.model_admin = ModelAdmin(_write_config(tmp_path), tmp_path / ".env")
    with TestClient(app) as c:
        yield c


def test_models_api_view_and_role_update(models_client: TestClient) -> None:
    res = models_client.get("/api/models")
    assert res.status_code == 200
    body = res.json()
    assert {r["name"] for r in body["roles"]} == {"research", "writer", "reviewer"}
    assert "ark-test-key" not in res.text

    res = models_client.put(
        "/api/models/roles/writer", json={"provider": "claude", "model": "claude-x"}
    )
    assert res.status_code == 200, res.text
    data = res.json()
    writer = next(r for r in data["models"]["roles"] if r["name"] == "writer")
    assert writer["provider"] == "claude" and writer["model"] == "claude-x"
    roles = {r["role"]: r for r in data["roles"]}
    assert roles["writer"]["provider"] == "claude"
    assert roles["writer"]["ready"] is False

    assert models_client.put("/api/models/roles/nope", json={"model": "x"}).status_code == 404
    res = models_client.put("/api/models/roles/writer", json={"model": " "})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "bad_request"
    assert "模型名不能为空" in res.json()["error"]["message"]


@respx.mock
def test_models_api_providers(models_client: TestClient, tmp_path: Path) -> None:
    res = models_client.put(
        "/api/models/providers/deepseek",
        json={
            "label": "DeepSeek",
            "kind": "openai",
            "baseUrl": "https://ds.test/v1",
            "apiKey": "sk-deepseek-secret",
        },
    )
    assert res.status_code == 200, res.text
    assert "sk-deepseek-secret" not in res.text
    data = res.json()
    prov = data["models"]["providers"]["deepseek"]
    assert prov["apiKeySet"] is True and prov["apiKeyEnv"] == "PROVIDER_DEEPSEEK_API_KEY"
    assert (tmp_path / ".env").exists()

    # 删除使用中的供应商 → 400；删除空闲的 → 200
    res = models_client.delete("/api/models/providers/ark")
    assert res.status_code == 400
    assert "还在用该供应商" in res.json()["error"]["message"]

    respx.get("https://ds.test/v1/models").mock(
        return_value=httpx.Response(200, json={"data": [{"id": "deepseek-chat"}]})
    )
    res = models_client.post("/api/models/providers/deepseek/test")
    assert res.status_code == 200
    assert res.json()["ok"] is True and res.json()["models"] == ["deepseek-chat"]

    # 切走 writer 后即可删除
    models_client.put("/api/models/roles/writer", json={"provider": "claude", "model": "c"})
    # claude 也被 writer/reviewer 使用，先把 reviewer 也切走
    models_client.put("/api/models/roles/reviewer", json={"provider": "ark", "model": "m"})
    models_client.put("/api/models/roles/writer", json={"provider": "ark", "model": "m"})
    res = models_client.delete("/api/models/providers/claude")
    assert res.status_code == 200
    assert "claude" not in res.json()["models"]["providers"]

    assert models_client.post("/api/models/providers/ghost/test").status_code == 404
    assert models_client.delete("/api/models/providers/ghost").status_code == 404
