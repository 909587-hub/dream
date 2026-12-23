import json
from pathlib import Path

import pytest

from app.model_config import (
    ModelsConfig,
    audit_roles,
    get_config,
    load_models_config,
    resolve_role,
)
from app.services.search_status import search_status

REPO_CONFIG = Path(__file__).resolve().parents[2] / "config" / "models.json"


def test_committed_config_is_valid():
    """守护仓库里真实的 config/models.json——其余用例走 tests/fixtures/models.json。"""
    cfg = load_models_config(REPO_CONFIG)
    assert set(cfg.roles) >= {"research", "outline", "writer", "vision", "image"}
    assert cfg.roles["research"].provider in cfg.providers
    assert cfg.imagePolicy.minWidth == 480


def test_unknown_role_and_provider_raise():
    with pytest.raises(KeyError):
        resolve_role("nope")


def test_dangling_references_rejected():
    raw = {
        "providers": {},
        "roles": {"writer": {"provider": "ghost", "model": "m"}},
    }
    with pytest.raises(ValueError):
        ModelsConfig.model_validate(raw)

    raw_search = {
        "providers": {},
        "roles": {},
        "search": {"chain": ["missing"], "providers": {}},
    }
    with pytest.raises(ValueError):
        ModelsConfig.model_validate(raw_search)


def test_load_models_config_from_file(tmp_path):
    path = tmp_path / "models.json"
    path.write_text(
        json.dumps(
            {
                "providers": {
                    "p": {"kind": "anthropic", "baseUrl": "https://x.test", "apiKeyEnv": "K"}
                },
                "roles": {"writer": {"provider": "p", "model": "m", "temperature": 0.5}},
            }
        ),
        encoding="utf-8",
    )
    cfg = load_models_config(path)
    assert cfg.roles["writer"].temperature == 0.5
    assert cfg.providers["p"].kind == "anthropic"


def test_audit_roles_requires_api_key(monkeypatch):
    cfg = get_config()
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    roles = {r["role"]: r for r in audit_roles(cfg)}
    assert roles["writer"]["ready"] is False
    assert "ARK_API_KEY" in roles["writer"]["reason"]

    monkeypatch.setenv("ARK_API_KEY", "ark-test")
    roles = {r["role"]: r for r in audit_roles(cfg)}
    assert all(r["ready"] for r in roles.values())


def test_resolve_role_env_overrides_base_url(monkeypatch):
    cfg = get_config()
    monkeypatch.setenv("ANTHROPIC_BASE_URL", "https://proxy.test")
    r = resolve_role("writer", cfg)  # writer 默认不是 anthropic，仅验证 baseUrlEnv 机制
    assert r.base_url

    provider_cfg = cfg.model_copy(deep=True)
    provider_cfg.roles["writer"] = provider_cfg.roles["writer"].model_copy(
        update={"provider": "anthropic"}
    )
    r = resolve_role("writer", provider_cfg)
    assert r.base_url == "https://proxy.test"
    assert r.provider_kind == "anthropic"


def test_search_status_chain(monkeypatch):
    cfg = get_config()
    monkeypatch.setenv("ARK_API_KEY", "ark-test")
    status = {s["provider"]: s for s in search_status(cfg)}
    assert status["mock"]["degraded"] is True and status["mock"]["probed"] is True
    assert status["ark"]["ready"] is True
    assert status["ark"]["probed"] is False  # 还没真正发起过检索

    monkeypatch.delenv("ARK_API_KEY", raising=False)
    status = {s["provider"]: s for s in search_status(cfg)}
    assert status["ark"]["ready"] is False
    assert status["ark"]["reason"] == "API Key 未配置"
