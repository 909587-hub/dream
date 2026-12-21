"""结构化日志：JSON 格式、请求 ID 上下文与 HTTP 中间件。"""

from __future__ import annotations

import io
import json
import logging
from typing import Any

from fastapi.testclient import TestClient

from app.logging_setup import JsonFormatter, configure_logging, request_id_var


def _lines(buf: io.StringIO) -> list[dict[str, Any]]:
    return [json.loads(line) for line in buf.getvalue().splitlines() if line.strip()]


def test_json_formatter_includes_context_and_extras() -> None:
    formatter = JsonFormatter()
    token = request_id_var.set("req-123")
    try:
        record = logging.LogRecord(
            "app.test", logging.INFO, __file__, 1, "hello %s", ("world",), None
        )
        record.jobId = "j1"
        record.durationMs = 12.5
        payload = json.loads(formatter.format(record))
    finally:
        request_id_var.reset(token)
    assert payload["level"] == "info"
    assert payload["logger"] == "app.test"
    assert payload["message"] == "hello world"
    assert payload["requestId"] == "req-123"
    assert payload["jobId"] == "j1"
    assert payload["durationMs"] == 12.5
    assert payload["ts"].endswith("Z")


def test_json_formatter_omits_missing_request_id_and_serializes_exceptions() -> None:
    formatter = JsonFormatter()
    try:
        raise ValueError("boom")
    except ValueError:
        import sys

        record = logging.LogRecord(
            "app.test", logging.ERROR, __file__, 1, "failed", (), sys.exc_info()
        )
    payload = json.loads(formatter.format(record))
    assert "requestId" not in payload
    assert "ValueError: boom" in payload["error"]


def test_configure_logging_writes_json_lines() -> None:
    root = logging.getLogger()
    saved_handlers = root.handlers[:]
    saved_level = root.level
    buf = io.StringIO()
    try:
        configure_logging("INFO", stream=buf)
        configure_logging("INFO", stream=buf)  # 重复调用不会叠加 handler
        logging.getLogger("app.unit").info("一条日志", extra={"step": "outline"})
        rows = _lines(buf)
    finally:
        for handler in root.handlers[:]:
            if handler not in saved_handlers:
                root.removeHandler(handler)
        root.setLevel(saved_level)
    assert rows == [
        {
            "ts": rows[0]["ts"],
            "level": "info",
            "logger": "app.unit",
            "message": "一条日志",
            "step": "outline",
        }
    ]


def test_request_id_middleware_echoes_and_generates(
    client: TestClient, app: Any, monkeypatch: Any
) -> None:
    buf = io.StringIO()
    configure_logging("INFO", stream=buf)

    res = client.get("/api/health", headers={"X-Request-ID": "trace-abc.123"})
    assert res.headers["x-request-id"] == "trace-abc.123"

    res2 = client.get("/api/health")
    generated = res2.headers["x-request-id"]
    assert len(generated) == 16 and generated.isalnum()

    # 非法字符被剔除，空值退回自动生成
    res3 = client.get("/api/health", headers={"X-Request-ID": "bad id!<>"})
    assert res3.headers["x-request-id"] == "badid"

    rows = [r for r in _lines(buf) if r.get("message") == "http_request"]
    assert any(
        r.get("requestId") == "trace-abc.123"
        and r.get("path") == "/api/health"
        and r.get("status") == 200
        and r.get("method") == "GET"
        and isinstance(r.get("durationMs"), int | float)
        for r in rows
    )
    assert any(r.get("requestId") == generated for r in rows)
