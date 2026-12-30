"""config/models.json 的 Pydantic 模型与角色解析。

统一模型配置是唯一数据源：代码里不写死模型名，流水线只认角色名。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.settings import get_settings


class ProviderConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    label: str = ""
    kind: Literal["openai", "anthropic"] = "openai"
    baseUrl: str = ""
    baseUrlEnv: str | None = None
    apiKeyEnv: str | None = None


class RoleConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    label: str = ""
    provider: str
    model: str
    api: str = "chat"
    tools: list[str] = Field(default_factory=list)
    temperature: float | None = None
    maxOutputTokens: int | None = None
    size: str | None = None
    watermark: bool | None = None


class SearchProviderConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    label: str = ""
    apiKeyEnv: str | None = None
    baseUrl: str = ""


class SearchConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    chain: list[str] = Field(default_factory=list)
    parallel: list[str] = Field(default_factory=list)
    providers: dict[str, SearchProviderConfig] = Field(default_factory=dict)


class ImagePolicy(BaseModel):
    model_config = ConfigDict(extra="allow")

    preferOriginal: bool = True
    fallbackToGenerated: bool = True
    candidatesPerSection: int = 6
    minWidth: int = 480
    trustedDomainHint: list[str] = Field(default_factory=list)


class ModelsConfig(BaseModel):
    model_config = ConfigDict(extra="allow")

    providers: dict[str, ProviderConfig]
    roles: dict[str, RoleConfig]
    search: SearchConfig = Field(default_factory=SearchConfig)
    imagePolicy: ImagePolicy = Field(default_factory=ImagePolicy)

    @model_validator(mode="after")
    def _validate_references(self) -> ModelsConfig:
        for name, role in self.roles.items():
            if role.provider not in self.providers:
                raise ValueError(f'角色 "{name}" 指向未知 provider "{role.provider}"')
        for name in self.search.chain:
            if name not in self.search.providers:
                raise ValueError(f'搜索链路引用了未声明的 provider "{name}"')
        for name in self.search.parallel:
            if name not in self.search.providers:
                raise ValueError(f'并发搜索引用了未声明的 provider "{name}"')
        return self


def load_models_config(path: Path) -> ModelsConfig:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return ModelsConfig.model_validate(raw)


@lru_cache
def get_config() -> ModelsConfig:
    return load_models_config(get_settings().config_path)


@dataclass(frozen=True)
class ResolvedRole:
    role_name: str
    label: str
    provider_name: str
    provider_kind: str
    base_url: str
    api_key: str | None
    model: str
    api: str
    tools: list[str] = field(default_factory=list)
    temperature: float | None = None
    max_output_tokens: int | None = None
    size: str | None = None
    watermark: bool | None = None


def resolve_role(role_name: str, cfg: ModelsConfig | None = None) -> ResolvedRole:
    cfg = cfg or get_config()
    role = cfg.roles.get(role_name)
    if role is None:
        raise KeyError(f'未知角色 "{role_name}"，请检查 config/models.json 的 roles')

    provider = cfg.providers.get(role.provider)
    if provider is None:
        raise KeyError(f'角色 "{role_name}" 指向未知 provider "{role.provider}"')

    base_url = (provider.baseUrlEnv and os.environ.get(provider.baseUrlEnv)) or provider.baseUrl
    api_key = os.environ.get(provider.apiKeyEnv) if provider.apiKeyEnv else None

    return ResolvedRole(
        role_name=role_name,
        label=role.label or role_name,
        provider_name=role.provider,
        provider_kind=provider.kind,
        base_url=(base_url or "").rstrip("/"),
        api_key=api_key,
        model=role.model,
        api=role.api,
        tools=list(role.tools),
        temperature=role.temperature,
        max_output_tokens=role.maxOutputTokens,
        size=role.size,
        watermark=role.watermark,
    )


def audit_roles(cfg: ModelsConfig | None = None) -> list[dict[str, Any]]:
    """启动自检：逐个角色报告凭证是否齐全。"""
    cfg = cfg or get_config()
    out: list[dict[str, Any]] = []
    for name in cfg.roles:
        try:
            r = resolve_role(name, cfg)
            ready = bool(r.base_url and r.api_key)
            if not r.api_key:
                api_key_env = cfg.providers[r.provider_name].apiKeyEnv
                reason = f"缺少环境变量 {api_key_env}"
            elif not r.base_url:
                reason = "缺少 baseUrl"
            else:
                reason = ""
            out.append(
                {
                    "role": name,
                    "label": r.label,
                    "provider": r.provider_name,
                    "model": r.model,
                    "ready": ready,
                    "reason": reason,
                }
            )
        except Exception as e:  # noqa: BLE001 — 与旧版一致，异常也作为状态返回
            out.append({"role": name, "ready": False, "reason": str(e)})
    return out
