"""搜索层：按 config.search.chain 顺序尝试，第一个可用的生效。

目前链路是 ark（方舟联网搜索）→ mock（插件未开通时的离线兜底）。
接口对上层稳定，将来接 Bing / Serper / Tavily 只需在这里加一个 provider。

状态语义与旧版一致：
- probed    是否真正发起过检索（未发起时只能说明"凭证齐全"，不能冒充"已开通"）
- last_error 只记录"试过并且失败了"的原因
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import quote

from app.model_config import ModelsConfig, get_config, resolve_role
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
    errors: list[str] = []

    for name in chain:
        try:
            hits = await _run_provider(name, query, limit=limit, intent=intent)
            _state.probed.add(name)
            if hits:
                _state.last_error.pop(name, None)
                return {
                    "provider": name,
                    "degraded": name == "mock",
                    "hits": hits,
                    "note": MOCK_NOTE if name == "mock" else "",
                }
            errors.append(f"{name}: 无结果")
        except Exception as e:  # noqa: BLE001 — 与旧版一致，任何 provider 失败都降级
            msg = str(e) or type(e).__name__
            _state.probed.add(name)
            _state.last_error[name] = msg
            errors.append(f"{name}: {msg}")

    return {"provider": "none", "degraded": True, "hits": [], "note": "；".join(errors)}


async def _run_provider(name: str, query: str, *, limit: int, intent: str) -> list[dict[str, Any]]:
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
