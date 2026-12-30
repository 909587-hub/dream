"""模型调用层。

按 provider.kind / role.api 分派，全部用 httpx 直连（与旧版 Node 实现一致，请求体完全可控）：
- OpenAI 兼容 /chat/completions（含方舟 chat）
- OpenAI 兼容 /responses（带 web_search 工具）
- Anthropic /v1/messages

不用官方 SDK 的原因：当前 openai / anthropic SDK 已切到 httpx2，且参数集合随版本变化
（如 anthropic 去掉了 temperature），会让多厂商兼容与测试拦截都变得脆弱。

对上层只暴露 complete() / complete_json() / complete_json_validated() / parse_loose_json()。
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from typing import Any, TypeVar

import httpx
from pydantic import BaseModel, ValidationError
from tenacity import AsyncRetrying, retry_if_exception, stop_after_attempt, wait_exponential

from app.model_config import ResolvedRole, resolve_role
from app.services import usage as usage_service

TIMEOUT_S = 300.0
MAX_ATTEMPTS = 3
RETRY_STATUS = frozenset({408, 409, 429, 500, 502, 503, 504})
# 测试里可以改小，避免真实等待
RETRY_MULTIPLIER = 1.0

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    def __init__(self, message: str, *, status: int | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


@dataclass
class Completion:
    text: str
    citations: list[dict[str, str]] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)
    finish_reason: str = ""


def _retryable(exc: BaseException) -> bool:
    if isinstance(exc, httpx.TransportError):
        return True
    return isinstance(exc, LLMError) and exc.status in RETRY_STATUS


async def _with_retry(fn: Any) -> Any:
    async for attempt in AsyncRetrying(
        stop=stop_after_attempt(MAX_ATTEMPTS),
        wait=wait_exponential(multiplier=RETRY_MULTIPLIER, min=0, max=10),
        retry=retry_if_exception(_retryable),
        reraise=True,
    ):
        with attempt:
            return await fn()
    raise AssertionError("unreachable")  # pragma: no cover


async def _post_json(url: str, headers: dict[str, str], body: dict[str, Any]) -> dict[str, Any]:
    async with httpx.AsyncClient(timeout=TIMEOUT_S) as client:
        res = await client.post(
            url, headers={"Content-Type": "application/json", **headers}, json=body
        )
    text = res.text
    try:
        data = res.json()
    except ValueError as e:
        raise LLMError(
            f"{res.status_code} 返回非 JSON：{text[:300]}", status=res.status_code
        ) from e
    if not isinstance(data, dict):
        data = {"value": data}
    if res.status_code >= 400 or data.get("error"):
        err = data.get("error")
        if isinstance(err, dict):
            message = str(err.get("message") or f"HTTP {res.status_code}")
        elif err:
            message = str(err)
        else:
            message = f"HTTP {res.status_code}"
        raise LLMError(message, status=res.status_code)
    return data


async def complete(
    role_name: str,
    *,
    system: str | None = None,
    prompt: str,
    images: list[str] | None = None,
    json_mode: bool = False,
    max_tokens: int | None = None,
) -> Completion:
    r = resolve_role(role_name)
    if max_tokens:
        r = replace(r, max_output_tokens=max_tokens)
    if not r.api_key:
        raise LLMError(f'角色 "{role_name}"（{r.provider_name}）缺少 API Key')
    images = images or []
    try:
        if r.provider_kind == "anthropic":
            comp = await _anthropic_call(r, system=system, prompt=prompt, images=images)
        elif r.api == "responses":
            comp = await _responses_call(r, system=system, prompt=prompt)
        else:
            comp = await _chat_call(
                r, system=system, prompt=prompt, images=images, json_mode=json_mode
            )
    except LLMError:
        raise
    except httpx.TimeoutException as e:
        raise LLMError("模型调用超时") from e
    except httpx.HTTPError as e:
        raise LLMError(f"模型调用失败：{e}") from e
    input_tokens, output_tokens = usage_service.parse_usage(comp.raw.get("usage"))
    usage_service.record(
        role_name,
        r.provider_name,
        r.model,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
    )
    return comp


# ---------- OpenAI 兼容 /chat/completions ----------


async def _chat_call(
    r: ResolvedRole,
    *,
    system: str | None,
    prompt: str,
    images: list[str],
    json_mode: bool,
) -> Completion:
    content: Any
    if images:
        content = [
            {"type": "text", "text": prompt},
            *[{"type": "image_url", "image_url": {"url": u}} for u in images],
        ]
    else:
        content = prompt

    messages: list[Any] = []
    if system:
        messages.append({"role": "system", "content": system})
    messages.append({"role": "user", "content": content})

    body: dict[str, Any] = {"model": r.model, "messages": messages}
    if r.temperature is not None:
        body["temperature"] = r.temperature
    if r.max_output_tokens:
        body["max_tokens"] = r.max_output_tokens
    if json_mode:
        body["response_format"] = {"type": "json_object"}

    headers = {"Authorization": f"Bearer {r.api_key}"}
    data = await _with_retry(lambda: _post_json(f"{r.base_url}/chat/completions", headers, body))
    choices = data.get("choices") or []
    message = (choices[0] or {}).get("message") or {} if choices else {}
    finish = str((choices[0] or {}).get("finish_reason") or "") if choices else ""
    return Completion(
        text=str(message.get("content") or ""), raw=data, finish_reason=finish
    )


# ---------- OpenAI 兼容 /responses（支持内置 web_search 工具） ----------


async def _responses_call(r: ResolvedRole, *, system: str | None, prompt: str) -> Completion:
    body: dict[str, Any] = {"model": r.model, "input": prompt}
    if system:
        body["instructions"] = system
    if r.max_output_tokens:
        body["max_output_tokens"] = r.max_output_tokens
    if r.tools:
        body["tools"] = [{"type": t} for t in r.tools]

    headers = {"Authorization": f"Bearer {r.api_key}"}
    data = await _with_retry(lambda: _post_json(f"{r.base_url}/responses", headers, body))

    text = str(data.get("output_text") or "")
    citations: list[dict[str, str]] = []
    output = data.get("output")
    if not text and isinstance(output, list):
        for item in output:
            if not isinstance(item, dict):
                continue
            for c in item.get("content") or []:
                if not isinstance(c, dict):
                    continue
                if c.get("type") in ("output_text", "text"):
                    text += str(c.get("text") or "")
                for ann in c.get("annotations") or []:
                    if isinstance(ann, dict) and ann.get("url"):
                        citations.append(
                            {"url": str(ann["url"]), "title": str(ann.get("title") or "")}
                        )
    return Completion(text=text, citations=citations, raw=data)


# ---------- Anthropic /v1/messages ----------


async def _anthropic_call(
    r: ResolvedRole, *, system: str | None, prompt: str, images: list[str]
) -> Completion:
    content: list[Any] = [{"type": "text", "text": prompt}]
    for url in images:
        content.append({"type": "image", "source": {"type": "url", "url": url}})

    body: dict[str, Any] = {
        "model": r.model,
        "max_tokens": r.max_output_tokens or 8000,
        "messages": [{"role": "user", "content": content}],
    }
    if system:
        body["system"] = system
    if r.temperature is not None:
        body["temperature"] = r.temperature

    headers = {"x-api-key": r.api_key or "", "anthropic-version": "2023-06-01"}
    data = await _with_retry(lambda: _post_json(f"{r.base_url}/v1/messages", headers, body))
    text = "".join(
        str(c.get("text") or "")
        for c in data.get("content") or []
        if isinstance(c, dict) and c.get("type") == "text"
    )
    return Completion(text=text, raw=data, finish_reason=str(data.get("stop_reason") or ""))


# ---------- JSON 解析与校验 ----------


async def complete_json(
    role_name: str,
    *,
    system: str | None = None,
    prompt: str,
    images: list[str] | None = None,
    max_tokens: int | None = None,
) -> tuple[Any, Completion]:
    comp = await complete(
        role_name, system=system, prompt=prompt, images=images, json_mode=True, max_tokens=max_tokens
    )
    if comp.finish_reason == "length" and not comp.text.strip():
        raise LLMError("模型输出被截断（达到最大 token 限制），未返回内容")
    return parse_loose_json(comp.text), comp


async def complete_json_validated[T: BaseModel](
    role_name: str,
    model_cls: type[T],
    *,
    system: str | None = None,
    prompt: str,
    images: list[str] | None = None,
) -> tuple[T, Completion]:
    """要求模型返回 JSON 并用 Pydantic 校验；校验失败时把错误反馈给模型重试一次。"""
    data, comp = await complete_json(role_name, system=system, prompt=prompt, images=images)
    try:
        return model_cls.model_validate(data), comp
    except ValidationError as e:
        hint = str(e.errors()[:3])[:500]
        retry_prompt = (
            f"{prompt}\n\n上一次返回的 JSON 未通过校验（{hint}），"
            "请严格按要求的结构修正后重新返回，只返回 JSON。"
        )
        data2, comp2 = await complete_json(
            role_name, system=system, prompt=retry_prompt, images=images
        )
        return model_cls.model_validate(data2), comp2


def parse_loose_json(text: str) -> Any:
    """容错解析模型返回的 JSON（模型爱加 ```json 围栏）。"""
    if not text or not text.strip():
        raise LLMError("模型返回了空内容")
    cleaned = re.sub(r"^\s*```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```\s*$", "", cleaned).strip()
    try:
        return json.loads(cleaned)
    except json.JSONDecodeError:
        # 退一步：抓第一个完整的 {...} 或 [...]
        m = re.search(r"[\[{]", cleaned)
        if m:
            start = m.start()
            closer = "}" if cleaned[start] == "{" else "]"
            end = cleaned.rfind(closer)
            if end > start:
                try:
                    return json.loads(cleaned[start : end + 1])
                except json.JSONDecodeError:
                    pass
        raise LLMError(f"模型未返回合法 JSON：{cleaned[:200]}") from None
