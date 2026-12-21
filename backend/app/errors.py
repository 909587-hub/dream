"""业务异常：统一错误响应格式 {"error": {"code", "message", "details"}}。"""

from __future__ import annotations

from typing import Any


class AppError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        status_code: int = 400,
        details: Any = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details

    def to_payload(self) -> dict[str, Any]:
        err: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details is not None:
            err["details"] = self.details
        return {"error": err}


class NotFoundError(AppError):
    def __init__(self, message: str) -> None:
        super().__init__("not_found", message, 404)


class BadRequestError(AppError):
    def __init__(self, message: str, code: str = "bad_request") -> None:
        super().__init__(code, message, 400)


class ConflictError(AppError):
    def __init__(self, code: str, message: str, details: Any = None) -> None:
        super().__init__(code, message, 409, details)


class RateLimitError(AppError):
    def __init__(self, message: str = "请求过于频繁，请稍后再试") -> None:
        super().__init__("rate_limited", message, 429)


class StepUnavailableError(AppError):
    def __init__(self, step: str) -> None:
        super().__init__("step_unavailable", f"步骤 {step} 暂不可用", 501)
