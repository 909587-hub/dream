"""Skill 公共结构与工具：把每一步的输入、模型调用、提示词和输出契约显式化。

每个步骤是一个 Skill：
- MANIFEST 描述名称、版本、依赖、模型角色与输出字段；
- preview() 用与真实执行相同的拼装函数生成“提交预览”，不触网、不调用模型。
"""

from __future__ import annotations

from typing import Any

from app.model_config import get_config, resolve_role


def input_item(
    key: str,
    label: str,
    source: str,
    value: Any = None,
    *,
    present: bool | None = None,
    summary: str = "",
    note: str = "",
    required: bool = True,
) -> dict[str, Any]:
    if present is None:
        present = value not in (None, "", [], {})
    return {
        "key": key,
        "label": label,
        "source": source,
        "required": required,
        "present": bool(present),
        "value": value,
        "summary": summary,
        "note": note,
    }


def role_fields(role_name: str) -> dict[str, Any]:
    """解析角色与就绪状态；不返回任何密钥，只说明缺少哪个环境变量。"""
    try:
        cfg = get_config()
        r = resolve_role(role_name, cfg)
        provider = cfg.providers.get(r.provider_name)
        ready = bool(r.base_url and r.api_key)
        reason = ""
        if not r.api_key:
            reason = (
                f"缺少环境变量 {provider.apiKeyEnv}"
                if provider and provider.apiKeyEnv
                else "缺少 API Key"
            )
        elif not r.base_url:
            reason = "缺少 baseUrl"
        return {
            "role": role_name,
            "roleLabel": r.label,
            "provider": r.provider_name,
            "model": r.model,
            "api": r.api,
            "temperature": r.temperature,
            "maxOutputTokens": r.max_output_tokens,
            "size": r.size,
            "ready": ready,
            "reason": reason,
        }
    except Exception as e:  # noqa: BLE001 — 角色配置缺失也作为预览信息返回
        return {
            "role": role_name,
            "roleLabel": role_name,
            "provider": "",
            "model": "",
            "api": "",
            "temperature": None,
            "maxOutputTokens": None,
            "size": None,
            "ready": False,
            "reason": str(e),
        }


def model_call(
    key: str,
    label: str,
    role: str,
    *,
    system: str = "",
    prompt: str = "",
    kind: str = "llm",
    output_format: str = "JSON",
    note: str = "",
    output_fields: list[dict[str, str]] | None = None,
    size: str | None = None,
) -> dict[str, Any]:
    fields = role_fields(role)
    if size is not None:
        fields["size"] = size
    return {
        "key": key,
        "label": label,
        "kind": kind,
        **fields,
        "system": system,
        "prompt": prompt,
        "outputFormat": output_format,
        "outputFields": output_fields or [],
        "note": note,
    }


def search_call(
    label: str,
    query: str,
    *,
    limit: int,
    intent: str,
    note: str = "",
    key: str = "search",
) -> dict[str, Any]:
    try:
        cfg = get_config()
        chain = [
            {"key": key, "label": getattr(cfg.search.providers.get(key), "label", "") or key}
            for key in cfg.search.chain
        ]
    except Exception:  # noqa: BLE001
        chain = []
    return {
        "key": key,
        "label": label,
        "kind": "search",
        "chain": chain,
        "query": query,
        "limit": limit,
        "intent": intent,
        "note": note,
    }


def _blocking_warnings(inputs: list[dict[str, Any]], calls: list[dict[str, Any]]) -> list[str]:
    warnings: list[str] = []
    for item in inputs:
        if item.get("required") and not item.get("present"):
            warnings.append(f"缺少输入：{item['label']}（{item['source']}）")
    seen_roles: set[str] = set()
    for call in calls:
        if call.get("kind") not in {"llm", "vision", "image"}:
            continue
        role = str(call.get("role") or "")
        if call.get("ready") or role in seen_roles:
            continue
        seen_roles.add(role)
        warnings.append(f"模型角色 {role} 未就绪：{call.get('reason') or '请检查配置'}")
    return warnings


def build_preview(
    skill: dict[str, Any],
    *,
    inputs: list[dict[str, Any]],
    calls: list[dict[str, Any]] | None = None,
    outputs: list[dict[str, Any]] | None = None,
    warnings: list[str] | None = None,
    params: dict[str, Any] | None = None,
    notes: list[str] | None = None,
) -> dict[str, Any]:
    calls = calls or []
    blocking = _blocking_warnings(inputs, calls)
    return {
        "skill": {
            key: skill.get(key)
            for key in ("key", "name", "version", "description", "step", "runnable")
        },
        "ready": not blocking,
        "inputs": inputs,
        "calls": calls,
        "outputs": outputs if outputs is not None else skill.get("outputs", []),
        "warnings": [*blocking, *(warnings or [])],
        "params": params or {},
        "notes": notes or [],
    }
