"""搜索层：config.search.parallel 里的 provider 并发检索并合并去重，
其余按 config.search.chain 顺序尝试，第一个可用的生效。

内置 provider：serper（Google 搜索，Serper.dev API）、bailian（阿里云百炼
联网搜索增强版 MCP）、ark（方舟联网搜索）、mock（未配置真实搜索时的离线兜底）。接口对上层稳定，接入新的搜索源只需
在这里加一个 provider 并在 config.search.chain 里排上。

状态语义与旧版一致：
- probed    是否真正发起过检索（未发起时只能说明"凭证齐全"，不能冒充"已开通"）
- last_error 只记录"试过并且失败了"的原因
"""

from __future__ import annotations

import asyncio
import json
import os
import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, quote, urlencode, urlsplit

import httpx

from app.model_config import ModelsConfig, SearchProviderConfig, get_config, resolve_role
from app.providers.llm import LLMError, complete, parse_loose_json

MOCK_NOTE = (
    "联网搜索未开通，当前为占位资料：流程可完整跑通，但资料与配图不是真实检索结果。"
    "前往 https://console.volcengine.com/common-buy/CC_content_plugin 开通后自动切换为真实检索。"
)

ARK_SYSTEM = """你是资料检索助手。请联网检索，并严格只返回 JSON，不要任何解释文字。
格式：{"hits":[{"title":"标题","url":"完整原文链接","snippet":"80字以内摘要","site":"站点名","date":"YYYY-MM-DD 或空"}]}
要求：
1. url 必须是检索到的真实网页地址，不得编造或拼接。
2. 优先权威来源：官方网站、政府机构、主流新闻媒体、学术机构。
3. 优先时效性强的内容。"""

ARK_IMAGE_SYSTEM = """你是配图线索检索助手。请联网检索「含有相关新闻图片或官方图片的网页」，严格只返回 JSON：
{"hits":[{"title":"标题","url":"网页地址","snippet":"该页面可能包含的图片内容描述","site":"站点名","date":"YYYY-MM-DD 或空"}]}
要求：
1. 返回的是**网页地址**（新闻报道页、官网新闻稿页、产品页），不是图片直链。
2. 强烈优先：官方网站新闻中心、主流新闻媒体报道页——这类页面的配图是可溯源的原图。
3. 不要返回图库站、聚合站、社交媒体。"""


@dataclass
class SearchState:
    probed: set[str] = field(default_factory=set)
    last_error: dict[str, str] = field(default_factory=dict)


_state = SearchState()


def reset_search_state() -> None:
    global _state
    _state = SearchState()


def host_of(url: str) -> str:
    try:
        host = _split_host(url)
    except ValueError:
        return ""
    return host.removeprefix("www.")


def _split_host(url: str) -> str:
    from urllib.parse import urlsplit

    parts = urlsplit(url)
    if not parts.hostname:
        raise ValueError("no hostname")
    return parts.hostname


async def search(query: str, *, limit: int = 8, intent: str = "research") -> dict[str, Any]:
    cfg = get_config()
    chain = list(cfg.search.chain) if cfg.search.chain else ["mock"]
    parallel = [
        name
        for name in (getattr(cfg.search, "parallel", None) or [])
        if name in cfg.search.providers
    ]
    errors: list[str] = []

    if parallel:
        results = await asyncio.gather(
            *(_try_provider(name, query, limit=limit, intent=intent) for name in parallel)
        )
        active: list[str] = []
        merged: list[dict[str, Any]] = []
        seen: set[str] = set()
        for name, (hits, err) in zip(parallel, results, strict=True):
            if err:
                errors.append(f"{name}: {err}")
                continue
            if not hits:
                errors.append(f"{name}: 无结果")
                continue
            active.append(name)
            for hit in hits:
                key = _hit_key(hit)
                if key and key in seen:
                    continue
                if key:
                    seen.add(key)
                merged.append(hit)
        if merged:
            return {
                "provider": "+".join(active),
                "degraded": False,
                "hits": merged,
                "note": "",
            }

    for name in chain:
        if name in parallel:
            continue
        hits, err = await _try_provider(name, query, limit=limit, intent=intent)
        if err:
            errors.append(f"{name}: {err}")
            continue
        if hits:
            return {
                "provider": name,
                "degraded": name == "mock",
                "hits": hits,
                "note": MOCK_NOTE if name == "mock" else "",
            }
        errors.append(f"{name}: 无结果")

    return {"provider": "none", "degraded": True, "hits": [], "note": "；".join(errors)}


async def _try_provider(
    name: str, query: str, *, limit: int, intent: str
) -> tuple[list[dict[str, Any]], str | None]:
    try:
        hits = await _run_provider(name, query, limit=limit, intent=intent)
        _state.probed.add(name)
        if hits:
            _state.last_error.pop(name, None)
        return hits, None
    except Exception as e:  # noqa: BLE001 — 与旧版一致，任何 provider 失败都降级
        msg = str(e) or type(e).__name__
        _state.probed.add(name)
        _state.last_error[name] = msg
        return [], msg


def _hit_key(hit: dict[str, Any]) -> str:
    image_url = hit.get("imageUrl")
    raw = image_url if isinstance(image_url, str) and image_url.strip() else hit.get("url")
    if not isinstance(raw, str):
        return ""
    if not raw:
        return ""
    try:
        parts = urlsplit(raw)
    except ValueError:
        return re.sub(r"[#?].*$", "", raw).lower().rstrip("/")
    if parts.scheme.lower() not in ("http", "https") or not parts.hostname:
        return re.sub(r"[#?].*$", "", raw).lower().rstrip("/")
    host = parts.hostname.lower().removeprefix("www.")
    try:
        port = parts.port
    except ValueError:
        port = None
    if port and port not in (80, 443):
        host = f"{host}:{port}"
    path = (parts.path or "").rstrip("/")
    query = [
        (k, v)
        for k, v in parse_qsl(parts.query, keep_blank_values=True)
        if not k.lower().startswith("utm")
    ]
    suffix = f"?{urlencode(query)}" if query else ""
    return f"{host}{path}{suffix}"


async def _run_provider(name: str, query: str, *, limit: int, intent: str) -> list[dict[str, Any]]:
    if name == "serper":
        return await _serper_search(query, limit=limit, intent=intent)
    if name == "bailian":
        return await _bailian_search(query, limit=limit, intent=intent)
    if name == "ark":
        return await _ark_search(query, limit=limit, intent=intent)
    if name == "mock":
        return _mock_search(query, limit=limit)
    raise RuntimeError(f'未知搜索 provider "{name}"')


async def _ark_search(query: str, *, limit: int, intent: str) -> list[dict[str, Any]]:
    r = resolve_role("research")
    if not r.api_key:
        raise LLMError("research 角色缺少 API Key")
    if "web_search" not in r.tools:
        raise LLMError("research 角色未配置 web_search 工具")

    comp = await complete(
        "research",
        system=ARK_IMAGE_SYSTEM if intent == "image" else ARK_SYSTEM,
        prompt=f"检索：{query}\n返回不超过 {limit} 条。",
    )

    hits: list[Any] = []
    try:
        parsed = parse_loose_json(comp.text)
        if isinstance(parsed, list):
            hits = parsed
        elif isinstance(parsed, dict):
            hits = parsed.get("hits") or []
    except LLMError:
        hits = []

    if not hits and comp.citations:
        hits = [
            {"title": c.get("title") or c.get("url"), "url": c.get("url"), "snippet": ""}
            for c in comp.citations
        ]

    out: list[dict[str, Any]] = []
    for h in hits:
        if not isinstance(h, dict):
            continue
        url = h.get("url")
        if not isinstance(url, str) or not re.match(r"^https?://", url):
            continue
        out.append(
            {
                "title": str(h.get("title") or "")[:200],
                "url": url,
                "snippet": str(h.get("snippet") or "")[:400],
                "site": str(h.get("site") or host_of(url)),
                "date": str(h.get("date") or ""),
            }
        )
    return out[:limit]


def _serper_provider(cfg: ModelsConfig | None = None) -> SearchProviderConfig:
    cfg = cfg or get_config()
    provider = cfg.search.providers.get("serper")
    return provider if provider is not None else SearchProviderConfig()


def _serper_api_key_env(cfg: ModelsConfig | None = None) -> str:
    provider = _serper_provider(cfg)
    return provider.apiKeyEnv or "SERPER_API_KEY"


async def _serper_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    try:
        async with httpx.AsyncClient(timeout=20.0) as client:
            resp = await client.post(
                url,
                json=payload,
                headers={"X-API-KEY": api_key, "Content-Type": "application/json"},
            )
            resp.raise_for_status()
            data = resp.json()
    except httpx.HTTPError as e:
        raise RuntimeError(f"serper 请求失败：{e}") from e
    return data if isinstance(data, dict) else {}


async def _serper_search(query: str, *, limit: int, intent: str) -> list[dict[str, Any]]:
    provider = _serper_provider()
    api_key_env = provider.apiKeyEnv or "SERPER_API_KEY"
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise LLMError(f"serper 缺少环境变量 {api_key_env}")

    base_url = (provider.baseUrl or "https://google.serper.dev").rstrip("/")
    is_image = intent == "image"
    url = f"{base_url}/images" if is_image else f"{base_url}/search"
    payload: dict[str, Any] = {"q": query, "num": max(1, min(int(limit), 20))}
    gl = getattr(provider, "gl", None)
    hl = getattr(provider, "hl", None)
    if gl:
        payload["gl"] = gl
    if hl:
        payload["hl"] = hl

    data = await _serper_post(url, api_key, payload)
    items = data.get("images" if is_image else "organic") or []

    out: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        link = item.get("link")
        if not isinstance(link, str) or not re.match(r"^https?://", link):
            continue
        hit: dict[str, Any] = {
            "title": str(item.get("title") or "")[:200],
            "url": link,
            "snippet": str(item.get("snippet") or item.get("title") or "")[:400],
            "site": str(item.get("source") or host_of(link)),
            "date": str(item.get("date") or ""),
        }
        if is_image:
            # 图片搜索直接返回原图地址与尺寸，上层可独立搜集图片，不必再抓结果页
            image_url = item.get("imageUrl")
            if isinstance(image_url, str) and re.match(r"^https?://", image_url):
                hit["imageUrl"] = image_url
            for src_key, dst_key in (("imageWidth", "width"), ("imageHeight", "height")):
                value = item.get(src_key)
                if isinstance(value, int) and value > 0:
                    hit[dst_key] = value
            thumb = item.get("thumbnailUrl")
            if isinstance(thumb, str) and re.match(r"^https?://", thumb):
                hit["thumbnailUrl"] = thumb
        out.append(hit)
    return out[:limit]


BAILIAN_MCP_URL = "https://dashscope.aliyuncs.com/api/v1/mcps/WebSearch/mcp"
BAILIAN_TOOL = "bailian_web_search"


def _bailian_provider(cfg: ModelsConfig | None = None) -> SearchProviderConfig:
    cfg = cfg or get_config()
    provider = cfg.search.providers.get("bailian")
    return provider if provider is not None else SearchProviderConfig()


def _bailian_api_key_env(cfg: ModelsConfig | None = None) -> str:
    provider = _bailian_provider(cfg)
    return provider.apiKeyEnv or "DASHSCOPE_API_KEY"


def _parse_mcp_payload(resp: httpx.Response) -> dict[str, Any]:
    ctype = resp.headers.get("content-type", "")
    if "text/event-stream" in ctype:
        for line in reversed(resp.text.splitlines()):
            if not line.startswith("data:"):
                continue
            raw = line[5:].strip()
            if not raw or raw == "[DONE]":
                continue
            try:
                obj = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict):
                return obj
        raise RuntimeError("bailian MCP 返回无法解析的 SSE 数据")
    try:
        data = resp.json()
    except ValueError as e:
        raise RuntimeError(f"bailian MCP 返回非 JSON：{e}") from e
    return data if isinstance(data, dict) else {}


async def _bailian_post(url: str, api_key: str, payload: dict[str, Any]) -> dict[str, Any]:
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }
    try:
        async with httpx.AsyncClient(timeout=30.0) as client:
            resp = await client.post(url, json=payload, headers=headers)
            resp.raise_for_status()
            return _parse_mcp_payload(resp)
    except httpx.HTTPError as e:
        raise RuntimeError(f"bailian 请求失败：{e}") from e


async def _bailian_search(query: str, *, limit: int, intent: str) -> list[dict[str, Any]]:
    provider = _bailian_provider()
    api_key_env = provider.apiKeyEnv or "DASHSCOPE_API_KEY"
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise LLMError(f"bailian 缺少环境变量 {api_key_env}")

    url = (provider.baseUrl or BAILIAN_MCP_URL).rstrip("/")
    tool = getattr(provider, "tool", None) or BAILIAN_TOOL
    search_query = f"{query} 图片" if intent == "image" else query
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": tool,
            "arguments": {"query": search_query, "count": max(1, min(int(limit), 20))},
        },
    }
    data = await _bailian_post(url, api_key, payload)
    if data.get("error"):
        err = data["error"]
        msg = err.get("message") if isinstance(err, dict) else str(err)
        raise RuntimeError(f"bailian MCP 错误：{msg}")
    result = data.get("result")
    if not isinstance(result, dict):
        raise RuntimeError("bailian MCP 缺少 result")

    texts = [
        str(item.get("text") or "")
        for item in (result.get("content") or [])
        if isinstance(item, dict) and item.get("type") == "text"
    ]
    text = "\n".join(t for t in texts if t)
    if result.get("isError"):
        raise RuntimeError(f"bailian MCP 调用失败：{text[:200] or '未知错误'}")
    if not text:
        raise RuntimeError("bailian MCP 返回内容为空")

    try:
        parsed = json.loads(text)
    except json.JSONDecodeError:
        parsed = parse_loose_json(text)
    pages = parsed.get("pages") if isinstance(parsed, dict) else parsed

    out: list[dict[str, Any]] = []
    for page in pages or []:
        if not isinstance(page, dict):
            continue
        link = page.get("url")
        if not isinstance(link, str) or not re.match(r"^https?://", link):
            continue
        out.append(
            {
                "title": str(page.get("title") or "")[:200],
                "url": link,
                "snippet": str(page.get("snippet") or page.get("title") or "")[:400],
                "site": str(page.get("hostname") or host_of(link)),
                "date": str(page.get("date") or ""),
            }
        )
    return out[:limit]


def _mock_search(query: str, *, limit: int) -> list[dict[str, Any]]:
    base = str(query)[:40]
    count = min(limit, 4)
    return [
        {
            "title": f"[占位] 关于「{base}」的参考资料 {i + 1}",
            "url": f"https://example.com/placeholder/{quote(base, safe='')}/{i + 1}",
            "snippet": f"这是占位摘要，用于在联网搜索未开通时跑通流程。真实运行时此处为「{base}」的检索摘要。",
            "site": "example.com",
            "date": "",
            "placeholder": True,
        }
        for i in range(count)
    ]


def search_status(cfg: ModelsConfig | None = None) -> list[dict[str, Any]]:
    """给前端的搜索能力体检。"""
    cfg = cfg or get_config()
    chain = list(cfg.search.chain) if cfg.search.chain else []
    out: list[dict[str, Any]] = []
    for name in chain:
        label = cfg.search.providers[name].label if name in cfg.search.providers else ""
        if name == "mock":
            out.append(
                {
                    "provider": name,
                    "label": label or "mock",
                    "ready": True,
                    "probed": True,
                    "degraded": True,
                }
            )
            continue
        if name == "serper":
            ready = False
            probed = "serper" in _state.probed
            api_key_env = _serper_api_key_env(cfg)
            if not os.environ.get(api_key_env):
                reason = "API Key 未配置"
                probed = True
            else:
                reason = _state.last_error.get("serper", "")
                ready = not reason
            out.append(
                {
                    "provider": "serper",
                    "label": label or "serper",
                    "ready": ready,
                    "probed": probed,
                    "reason": reason,
                    "degraded": False,
                }
            )
            continue
        if name == "bailian":
            ready = False
            probed = "bailian" in _state.probed
            api_key_env = _bailian_api_key_env(cfg)
            if not os.environ.get(api_key_env):
                reason = "API Key 未配置"
                probed = True
            else:
                reason = _state.last_error.get("bailian", "")
                ready = not reason
            out.append(
                {
                    "provider": "bailian",
                    "label": label or "bailian",
                    "ready": ready,
                    "probed": probed,
                    "reason": reason,
                    "degraded": False,
                }
            )
            continue
        if name == "ark":
            ready = False
            probed = "ark" in _state.probed
            reason = ""
            try:
                r = resolve_role("research", cfg)
                if not r.api_key:
                    reason = "API Key 未配置"
                    probed = True
                elif "web_search" not in r.tools:
                    reason = "未配置 web_search 工具"
                    probed = True
                else:
                    reason = _state.last_error.get("ark", "")
                    ready = not reason
            except Exception as e:  # noqa: BLE001
                reason = str(e)
                probed = True
            out.append(
                {
                    "provider": "ark",
                    "label": label or "ark",
                    "ready": ready,
                    "probed": probed,
                    "reason": reason,
                    "degraded": False,
                }
            )
            continue
        out.append(
            {
                "provider": name,
                "label": label or name,
                "ready": False,
                "probed": name in _state.probed,
                "reason": _state.last_error.get(name, ""),
                "degraded": False,
            }
        )
    return out
