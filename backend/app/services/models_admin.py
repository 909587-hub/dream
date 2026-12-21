"""模型管理：在界面上切换角色所用供应商/模型，维护供应商（baseUrl、密钥、类型）。

落盘规则（与迁移前的实现一致）：
- 供应商与角色写 config/models.json（原子替换，保留其余字段与注释）
- 密钥只写 .env（chmod 600），配置里只留环境变量名；同时更新当前进程的环境变量
- 任何接口返回都不带密钥原文
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import re
from pathlib import Path
from typing import Any

import httpx

from app.errors import BadRequestError, NotFoundError
from app.model_config import ModelsConfig, audit_roles, get_config

PROVIDER_KINDS: list[str] = ["openai", "anthropic"]
ROLE_APIS: list[str] = ["chat", "responses", "images", "messages"]

ENV_NAME_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
PROVIDER_NAME_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
BASE_URL_RE = re.compile(r"^https?://[^\s/]+")
TEST_TIMEOUT_S = 15.0


def _is_env_name(value: Any) -> bool:
    return isinstance(value, str) and bool(ENV_NAME_RE.match(value))


def _default_key_env(name: str) -> str:
    return f"PROVIDER_{re.sub(r'[^A-Z0-9]', '_', name.upper())}_API_KEY"


def _provider_view(name: str, provider: dict[str, Any]) -> dict[str, Any]:
    """给界面的脱敏视图：只说明密钥在不在环境变量里，不返回原文。"""
    env = str(provider.get("apiKeyEnv") or "")
    env_name = env if _is_env_name(env) else ""
    has_key = bool(env_name and os.environ.get(env_name))
    return {
        "name": name,
        "label": provider.get("label") or name,
        "kind": provider.get("kind") or "openai",
        "baseUrl": provider.get("baseUrl") or "",
        "apiKeyEnv": env_name,
        "apiKeySet": has_key,
        "apiKeySource": "env" if has_key else "",
    }


class ModelAdmin:
    """读写 config/models.json 与 .env；路径可注入，便于测试用临时文件。"""

    def __init__(self, config_path: Path, env_path: Path) -> None:
        self.config_path = Path(config_path)
        self.env_path = Path(env_path)

    # ---------- 读写 ----------

    def _load_raw(self) -> dict[str, Any]:
        raw = json.loads(self.config_path.read_text(encoding="utf-8"))
        if not isinstance(raw, dict):
            raise ValueError("config/models.json 格式不合法")
        return raw

    def load_config(self) -> ModelsConfig:
        return ModelsConfig.model_validate(self._load_raw())

    def _save_raw(self, raw: dict[str, Any]) -> None:
        ModelsConfig.model_validate(raw)  # 落盘前校验引用完整性
        tmp = self.config_path.with_name(self.config_path.name + ".tmp")
        tmp.write_text(json.dumps(raw, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, self.config_path)
        get_config.cache_clear()

    def _write_env(self, name: str, value: str) -> None:
        if "\r" in value or "\n" in value:
            raise BadRequestError("密钥格式不合法")
        lines: list[str] = []
        if self.env_path.exists():
            lines = self.env_path.read_text(encoding="utf-8").split("\n")
            if lines and lines[-1] == "":
                lines.pop()
        found = False
        for i, raw in enumerate(lines):
            eq = raw.find("=")
            if eq > 0 and raw[:eq].strip() == name:
                lines[i] = f"{name}={value}"
                found = True
        if not found:
            lines.append(f"{name}={value}")
        self.env_path.parent.mkdir(parents=True, exist_ok=True)
        self.env_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        with contextlib.suppress(OSError):  # pragma: no cover — 部分文件系统不支持 chmod
            os.chmod(self.env_path, 0o600)
        os.environ[name] = value

    # ---------- 视图 ----------

    def view(self, cfg: ModelsConfig | None = None) -> dict[str, Any]:
        raw = self._load_raw()
        cfg = cfg or ModelsConfig.model_validate(raw)
        audit = {a["role"]: a for a in audit_roles(cfg)}
        roles: list[dict[str, Any]] = []
        for name, role in cfg.roles.items():
            a = audit.get(name, {})
            roles.append(
                {
                    "name": name,
                    "label": role.label or name,
                    "provider": role.provider,
                    "model": role.model or "",
                    "api": role.api or "chat",
                    "temperature": role.temperature,
                    "maxOutputTokens": role.maxOutputTokens,
                    "ready": bool(a.get("ready")),
                    "reason": a.get("reason") or "",
                }
            )
        raw_providers = raw.get("providers") or {}
        providers = {
            name: _provider_view(name, p)
            for name, p in raw_providers.items()
            if isinstance(p, dict)
        }
        return {"roles": roles, "providers": providers, "kinds": PROVIDER_KINDS, "apis": ROLE_APIS}

    # ---------- 角色 ----------

    def update_role(self, name: str, patch: dict[str, Any] | None = None) -> None:
        """切换某个角色的供应商 / 模型 / 参数。"""
        patch = patch or {}
        raw = self._load_raw()
        roles = raw.get("roles") or {}
        role = roles.get(name)
        if not isinstance(role, dict):
            raise NotFoundError(f"未知角色 {name}")

        providers = raw.get("providers") or {}
        raw_provider = patch.get("provider")
        provider_name = str(
            raw_provider if raw_provider is not None else role.get("provider") or ""
        ).strip()
        if provider_name not in providers:
            raise BadRequestError(f"未知供应商 {provider_name or '（空）'}")

        raw_model = patch.get("model")
        model = str(raw_model if raw_model is not None else role.get("model") or "").strip()
        if not model:
            raise BadRequestError("模型名不能为空")

        next_role = dict(role)
        next_role["provider"] = provider_name
        next_role["model"] = model

        api_val = patch.get("api")
        if api_val is not None and api_val != "":
            api = str(api_val)
            if api not in ROLE_APIS:
                raise BadRequestError(f"调用方式只支持 {' / '.join(ROLE_APIS)}")
            next_role["api"] = api

        temp = patch.get("temperature")
        if temp is not None and temp != "" and not isinstance(temp, bool):
            try:
                t = float(temp)
            except (TypeError, ValueError):
                t = math.nan
            if not math.isfinite(t) or t < 0 or t > 2:
                raise BadRequestError("temperature 需在 0 ~ 2 之间")
            next_role["temperature"] = t

        self._save_raw({**raw, "roles": {**roles, name: next_role}})

    # ---------- 供应商 ----------

    def save_provider(self, name: str, patch: dict[str, Any] | None = None) -> None:
        """新增或修改供应商。apiKey 留空表示保持原有密钥不变。"""
        patch = patch or {}
        key = str(name or "").strip().lower()
        if not PROVIDER_NAME_RE.match(key):
            raise BadRequestError("供应商标识需小写字母开头，只含小写字母、数字、-、_，最长 32 位")

        raw = self._load_raw()
        providers = raw.get("providers") or {}
        existing = providers.get(key)
        existing = existing if isinstance(existing, dict) else None

        def pick(field: str, default: Any) -> Any:
            v = patch.get(field)
            return v if v is not None else default

        base_url = (
            str(pick("baseUrl", existing.get("baseUrl", "") if existing else ""))
            .strip()
            .rstrip("/")
        )
        if not BASE_URL_RE.match(base_url):
            raise BadRequestError("baseUrl 需以 http:// 或 https:// 开头")

        kind = str(pick("kind", existing.get("kind", "openai") if existing else "openai"))
        if kind not in PROVIDER_KINDS:
            raise BadRequestError(f"kind 只支持 {' / '.join(PROVIDER_KINDS)}")

        label = str(pick("label", existing.get("label", key) if existing else key)).strip() or key

        provider = dict(existing or {})
        provider["label"] = label
        provider["kind"] = kind
        provider["baseUrl"] = base_url

        new_key = str(patch.get("apiKey") or "").strip()
        if new_key:
            env_name = (
                existing.get("apiKeyEnv")
                if existing and _is_env_name(existing.get("apiKeyEnv"))
                else _default_key_env(key)
            )
            self._write_env(str(env_name), new_key)
            provider["apiKeyEnv"] = env_name
        elif not provider.get("apiKeyEnv"):
            provider["apiKeyEnv"] = _default_key_env(key)

        self._save_raw({**raw, "providers": {**providers, key: provider}})

    def delete_provider(self, name: str) -> None:
        raw = self._load_raw()
        providers = raw.get("providers") or {}
        if name not in providers:
            raise NotFoundError("供应商不存在")
        used = [
            n
            for n, r in (raw.get("roles") or {}).items()
            if isinstance(r, dict) and r.get("provider") == name
        ]
        if used:
            raise BadRequestError(f"角色 {'、'.join(used)} 还在用该供应商，请先切到其他供应商")
        next_providers = {k: v for k, v in providers.items() if k != name}
        self._save_raw({**raw, "providers": next_providers})

    async def test_provider(self, name: str) -> dict[str, Any]:
        """测试供应商连通性：拉一次模型列表（不产生生成费用）。"""
        cfg = self.load_config()
        provider = cfg.providers.get(name)
        if provider is None:
            raise NotFoundError("供应商不存在")

        base_url = (
            (provider.baseUrlEnv and os.environ.get(provider.baseUrlEnv)) or provider.baseUrl or ""
        ).rstrip("/")
        api_key = os.environ.get(provider.apiKeyEnv) if provider.apiKeyEnv else None
        if not base_url:
            return {"ok": False, "error": "缺少 baseUrl"}
        if not api_key:
            env_name = provider.apiKeyEnv
            hint = f"环境变量 {env_name}" if _is_env_name(env_name) else "尚未配置"
            return {"ok": False, "error": f"缺少密钥（{hint}）"}

        if provider.kind == "anthropic":
            url = f"{base_url}/v1/models"
            headers = {"x-api-key": api_key, "anthropic-version": "2023-06-01"}
        else:
            url = f"{base_url}/models"
            headers = {"Authorization": f"Bearer {api_key}"}

        try:
            async with httpx.AsyncClient(timeout=TEST_TIMEOUT_S) as client:
                res = await client.get(url, headers=headers)
            text = res.text
            if res.status_code >= 400:
                return {
                    "ok": False,
                    "status": res.status_code,
                    "error": f"HTTP {res.status_code}：{text[:200]}",
                }
            try:
                data = res.json()
            except ValueError:
                data = None
            items: list[Any] = []
            if isinstance(data, dict):
                if isinstance(data.get("data"), list):
                    items = data["data"]
                elif isinstance(data.get("models"), list):
                    items = data["models"]
            models: list[str] = []
            for m in items:
                if not isinstance(m, dict):
                    continue
                mid = m.get("id") or m.get("name") or m.get("model") or ""
                if mid:
                    models.append(str(mid))
            return {
                "ok": True,
                "status": res.status_code,
                "count": len(models),
                "models": models[:200],
            }
        except Exception as e:  # noqa: BLE001 — 连接失败原因原样返回给界面
            return {"ok": False, "error": str(e) or type(e).__name__}
