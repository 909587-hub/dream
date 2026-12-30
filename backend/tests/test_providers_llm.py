"""LLM 调用层测试（respx 拦截 HTTP，不触网）。"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import httpx
import pytest
import respx
from pydantic import BaseModel, Field

from app.model_config import ResolvedRole
from app.providers import llm
from app.providers.llm import LLMError, complete, complete_json, complete_json_validated

ARK_BASE = "https://ark.cn-beijing.volces.com/api/v3"


@pytest.fixture(autouse=True)
def fast_retry(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(llm, "RETRY_MULTIPLIER", 0.001)


@pytest.fixture
def ark_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ARK_API_KEY", "test-key")


def _chat_response(text: str = "你好") -> dict[str, Any]:
    return {
        "id": "chatcmpl-1",
        "object": "chat.completion",
        "created": 1,
        "model": "m",
        "choices": [
            {"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}
        ],
        "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2},
    }


async def test_missing_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("ARK_API_KEY", raising=False)
    with pytest.raises(LLMError) as ei:
        await complete("writer", prompt="hi")
    assert ei.value.message == '角色 "writer"（ark）缺少 API Key'


@respx.mock
async def test_chat_completion_and_body(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(
        return_value=httpx.Response(200, json=_chat_response())
    )
    comp = await complete("writer", system="系统", prompt="写点东西")
    assert comp.text == "你好"
    req = route.calls.last.request
    assert req.headers["authorization"] == "Bearer test-key"
    body = httpx.Response(200, content=req.content).json()
    assert body["model"] == "doubao-seed-2-1-pro-260915"
    assert body["messages"] == [
        {"role": "system", "content": "系统"},
        {"role": "user", "content": "写点东西"},
    ]
    assert body["temperature"] == 0.75
    assert body["max_tokens"] == 16000
    assert "response_format" not in body


@respx.mock
async def test_chat_json_mode_and_images(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(
        return_value=httpx.Response(200, json=_chat_response('{"ok": true}'))
    )
    data, comp = await complete_json("outline", prompt="返回 JSON")
    assert data == {"ok": True}
    assert comp.text == '{"ok": true}'
    body = httpx.Response(200, content=route.calls.last.request.content).json()
    assert body["response_format"] == {"type": "json_object"}
    assert body["temperature"] == 0.6

    await complete("vision", prompt="看图", images=["https://img/a.jpg", "https://img/b.jpg"])
    body = httpx.Response(200, content=route.calls.last.request.content).json()
    content = body["messages"][0]["content"]
    assert content[0] == {"type": "text", "text": "看图"}
    assert content[1] == {"type": "image_url", "image_url": {"url": "https://img/a.jpg"}}
    assert content[2]["image_url"]["url"] == "https://img/b.jpg"


@respx.mock
async def test_responses_api_output_text_and_tools(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/responses").mock(
        return_value=httpx.Response(
            200, json={"output_text": "检索结果", "output": [], "citations": []}
        )
    )
    comp = await complete("research", system="系统提示", prompt="检索：AI")
    assert comp.text == "检索结果"
    body = httpx.Response(200, content=route.calls.last.request.content).json()
    assert body == {
        "model": "doubao-seed-2-1-pro-260915",
        "input": "检索：AI",
        "instructions": "系统提示",
        "max_output_tokens": 8000,
        "tools": [{"type": "web_search"}],
    }


@respx.mock
async def test_responses_api_parses_output_and_annotations(ark_key: None) -> None:
    respx.post(f"{ARK_BASE}/responses").mock(
        return_value=httpx.Response(
            200,
            json={
                "output": [
                    {
                        "type": "message",
                        "content": [
                            {
                                "type": "output_text",
                                "text": "A",
                                "annotations": [
                                    {"url": "https://a.com/1", "title": "标题A"},
                                    {"title": "无链接"},
                                ],
                            },
                            {"type": "text", "text": "B"},
                        ],
                    }
                ]
            },
        )
    )
    comp = await complete("research", prompt="q")
    assert comp.text == "AB"
    assert comp.citations == [{"url": "https://a.com/1", "title": "标题A"}]


@respx.mock
async def test_responses_api_error(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/responses").mock(
        return_value=httpx.Response(400, json={"error": {"message": "bad key"}})
    )
    with pytest.raises(LLMError) as ei:
        await complete("research", prompt="q")
    assert ei.value.message == "bad key"
    assert route.call_count == 1


@respx.mock
async def test_anthropic_call(monkeypatch: pytest.MonkeyPatch) -> None:
    role = ResolvedRole(
        role_name="writer",
        label="Claude",
        provider_name="anthropic",
        provider_kind="anthropic",
        base_url="https://api.anthropic.com",
        api_key="sk-ant-test",
        model="claude-x",
        api="chat",
        temperature=0.3,
        max_output_tokens=1000,
    )
    monkeypatch.setattr(llm, "resolve_role", lambda name: role)
    route = respx.post("https://api.anthropic.com/v1/messages").mock(
        return_value=httpx.Response(
            200,
            json={
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": "claude-x",
                "content": [
                    {"type": "text", "text": "hello"},
                    {"type": "text", "text": "!"},
                ],
                "stop_reason": "end_turn",
                "stop_sequence": None,
                "usage": {"input_tokens": 1, "output_tokens": 2},
            },
        )
    )
    comp = await complete("writer", system="sys", prompt="hi", images=["https://img/a.jpg"])
    assert comp.text == "hello!"
    req = route.calls.last.request
    assert req.headers["x-api-key"] == "sk-ant-test"
    assert req.headers["anthropic-version"] == "2023-06-01"
    body = httpx.Response(200, content=req.content).json()
    assert body["model"] == "claude-x"
    assert body["max_tokens"] == 1000
    assert body["system"] == "sys"
    assert body["temperature"] == 0.3
    assert body["messages"] == [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "hi"},
                {"type": "image", "source": {"type": "url", "url": "https://img/a.jpg"}},
            ],
        }
    ]


@respx.mock
async def test_retry_on_429_then_success(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(
        side_effect=[
            httpx.Response(429, json={"error": {"message": "rate limited"}}),
            httpx.Response(200, json=_chat_response("ok")),
        ]
    )
    comp = await complete("writer", prompt="hi")
    assert comp.text == "ok"
    assert route.call_count == 2


@respx.mock
async def test_non_retryable_400(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(
        return_value=httpx.Response(400, json={"error": {"message": "bad request"}})
    )
    with pytest.raises(LLMError, match="bad request"):
        await complete("writer", prompt="hi")
    assert route.call_count == 1


@respx.mock
async def test_network_error_retried_then_raised(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(side_effect=httpx.ConnectError("boom"))
    with pytest.raises(LLMError):
        await complete("writer", prompt="hi")
    assert route.call_count == llm.MAX_ATTEMPTS


class _Outline(BaseModel):
    name: str = Field(min_length=1)


async def test_complete_json_validated_retries_once(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: list[str] = []
    replies: Iterator[tuple[Any, llm.Completion]] = iter(
        [
            ({"name": ""}, llm.Completion(text="")),
            ({"name": "ok"}, llm.Completion(text="")),
        ]
    )

    async def fake_complete_json(role: str, **kwargs: Any) -> tuple[Any, llm.Completion]:
        calls.append(kwargs["prompt"])
        return next(replies)

    monkeypatch.setattr(llm, "complete_json", fake_complete_json)
    model, _comp = await complete_json_validated("outline", _Outline, prompt="给个名字")
    assert model.name == "ok"
    assert len(calls) == 2
    assert "未通过校验" in calls[1]

    replies = iter(
        [({"name": ""}, llm.Completion(text="")), ({"name": ""}, llm.Completion(text=""))]
    )
    with pytest.raises(Exception):  # noqa: B017 — 第二次仍不合法时抛出校验错误
        await complete_json_validated("outline", _Outline, prompt="给个名字")


@respx.mock
async def test_complete_json_max_tokens_override_and_finish_reason(ark_key: None) -> None:
    route = respx.post(f"{ARK_BASE}/chat/completions").mock(
        return_value=httpx.Response(200, json=_chat_response('{"ok": true}'))
    )
    data, comp = await complete_json("outline", prompt="返回 JSON", max_tokens=16000)
    assert data == {"ok": True}
    assert comp.finish_reason == "stop"
    body = httpx.Response(200, content=route.calls.last.request.content).json()
    assert body["max_tokens"] == 16000


@respx.mock
async def test_complete_json_truncated_empty_text_raises_clear_error(ark_key: None) -> None:
    resp = _chat_response("")
    resp["choices"][0]["finish_reason"] = "length"
    respx.post(f"{ARK_BASE}/chat/completions").mock(return_value=httpx.Response(200, json=resp))
    with pytest.raises(LLMError) as ei:
        await complete_json("outline", prompt="返回 JSON")
    assert "截断" in ei.value.message
