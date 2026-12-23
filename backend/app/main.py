"""FastAPI 入口：路由、静态资源、生命周期（迁移 + worker）。"""

from __future__ import annotations

import asyncio
import logging
import re
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

import app.pipeline.handlers  # noqa: F401 — 导入即注册六步 handler（含正文评审）
from app.api.health import router as health_router
from app.api.jobs import router as jobs_router
from app.api.models import router as models_router
from app.api.pipeline import router as pipeline_router
from app.api.projects import router as projects_router
from app.api.skills import router as skills_router
from app.api.topics import router as topics_router
from app.api.usage import router as usage_router
from app.db import init_db, reset_db, run_migrations
from app.errors import AppError
from app.logging_setup import configure_logging, request_id_var
from app.providers.llm import LLMError
from app.services.models_admin import ModelAdmin
from app.services.rate_limit import RateLimiter
from app.settings import get_settings
from app.workers.runner import JobRunner

logger = logging.getLogger("app.http")
_REQUEST_ID_RE = re.compile(r"[^A-Za-z0-9._-]")


class SPAStaticFiles(StaticFiles):
    """托管前端构建产物：找不到文件且看起来是前端路由（无扩展名、非 /api）时回退到 index.html。"""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            response = await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            if exc.status_code != 404 or not self._is_spa_route(path):
                raise
            return await super().get_response("index.html", scope)
        if response.status_code == 404 and self._is_spa_route(path):
            return await super().get_response("index.html", scope)
        return response

    @staticmethod
    def _is_spa_route(path: str) -> bool:
        if path == "api" or path.startswith("api/"):
            return False
        last = path.rsplit("/", 1)[-1]
        return "." not in last


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    (settings.data_dir / "assets").mkdir(parents=True, exist_ok=True)

    db_url: str = getattr(app.state, "db_url", None) or settings.database_url
    db = init_db(db_url)
    if getattr(app.state, "run_migrations", True):
        await asyncio.to_thread(run_migrations, db_url)

    runner = JobRunner(
        db.session_factory,
        retry_base_delay=getattr(app.state, "retry_base_delay", 2.0),
        poll_interval=getattr(app.state, "poll_interval", 0.5),
    )
    app.state.runner = runner
    await runner.start()
    try:
        yield
    finally:
        await runner.stop()
        await db.dispose()
        reset_db()


def _register_request_context(app: FastAPI) -> None:
    """给每个请求分配/透传 X-Request-ID，并输出一条结构化访问日志。"""

    @app.middleware("http")
    async def request_context(request: Request, call_next: Any) -> Response:
        incoming = request.headers.get("x-request-id", "")
        rid = _REQUEST_ID_RE.sub("", incoming)[:64] or uuid.uuid4().hex[:16]
        token = request_id_var.set(rid)
        start = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:
            logger.exception(
                "http_request_failed",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "durationMs": round((time.perf_counter() - start) * 1000, 1),
                },
            )
            raise
        else:
            response.headers["X-Request-ID"] = rid
            logger.info(
                "http_request",
                extra={
                    "method": request.method,
                    "path": request.url.path,
                    "status": response.status_code,
                    "durationMs": round((time.perf_counter() - start) * 1000, 1),
                },
            )
            return response
        finally:
            request_id_var.reset(token)


def _register_error_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def _app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload())

    @app.exception_handler(LLMError)
    async def _llm_error(_: Request, exc: LLMError) -> JSONResponse:
        return JSONResponse(
            status_code=502,
            content={"error": {"code": "llm_error", "message": exc.message}},
        )

    @app.exception_handler(RequestValidationError)
    async def _validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_error",
                    "message": "请求参数不合法",
                    "details": jsonable_encoder(exc.errors()),
                }
            },
        )

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"error": {"code": "http_error", "message": str(exc.detail)}},
        )


def create_app(
    *,
    db_url: str | None = None,
    run_migrations_flag: bool = True,
    retry_base_delay: float = 2.0,
    poll_interval: float = 0.5,
) -> FastAPI:
    settings = get_settings()
    configure_logging(settings.log_level)
    app = FastAPI(title="AI 文章工作台", version="0.1.0", lifespan=lifespan)
    app.state.db_url = db_url
    app.state.run_migrations = run_migrations_flag
    app.state.retry_base_delay = retry_base_delay
    app.state.poll_interval = poll_interval
    app.state.rate_limiter = RateLimiter(settings.rate_limit_per_minute)
    app.state.model_admin = ModelAdmin(settings.config_path, settings.env_path)
    app.state.topic_profile_path = settings.data_dir / "topic_profile.json"
    _register_request_context(app)
    _register_error_handlers(app)

    app.include_router(health_router, prefix="/api")
    app.include_router(projects_router, prefix="/api")
    app.include_router(jobs_router, prefix="/api")
    app.include_router(pipeline_router, prefix="/api")
    app.include_router(usage_router, prefix="/api")
    app.include_router(models_router, prefix="/api")
    app.include_router(topics_router, prefix="/api")
    app.include_router(skills_router, prefix="/api")

    assets_dir = settings.data_dir / "assets"
    assets_dir.mkdir(parents=True, exist_ok=True)
    app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    if (settings.frontend_dist / "index.html").exists():
        app.mount("/", SPAStaticFiles(directory=settings.frontend_dist, html=True), name="frontend")
    else:

        @app.get("/", include_in_schema=False)
        def root() -> dict[str, str]:
            return {"name": "AI 文章工作台 API", "docs": "/docs", "health": "/api/health"}

    return app


app = create_app()
