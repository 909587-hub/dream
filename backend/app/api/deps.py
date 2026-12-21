"""通用接口依赖：限流等。"""

from __future__ import annotations

import logging

from fastapi import Request

from app.errors import RateLimitError
from app.services.rate_limit import RateLimiter

logger = logging.getLogger(__name__)


def enforce_rate_limit(request: Request) -> None:
    """按客户端 IP 限制会触发付费模型调用的接口频率（防止误点/脚本把调用打爆）。"""
    limiter = getattr(request.app.state, "rate_limiter", None)
    if not isinstance(limiter, RateLimiter) or not limiter.enabled:
        return
    client = request.client.host if request.client else "unknown"
    if not limiter.allow(f"steps:{client}"):
        logger.warning("rate_limited", extra={"client": client, "path": request.url.path})
        raise RateLimitError()
