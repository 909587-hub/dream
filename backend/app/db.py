"""异步数据库连接、会话与 Alembic 迁移入口。

默认库为 SQLite 单文件 data/app.db；测试可通过 init_db(url) 指向临时库。
"""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path

from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from app.settings import get_settings

BACKEND_DIR = Path(__file__).resolve().parents[1]


class Base(DeclarativeBase):
    pass


class Database:
    def __init__(self, url: str) -> None:
        self.url = url
        self.engine: AsyncEngine = create_async_engine(url)
        self.session_factory: async_sessionmaker[AsyncSession] = async_sessionmaker(
            self.engine, expire_on_commit=False
        )

    async def dispose(self) -> None:
        await self.engine.dispose()


_db: Database | None = None


def init_db(url: str) -> Database:
    global _db
    _db = Database(url)
    return _db


def get_db() -> Database:
    global _db
    if _db is None:
        path = get_settings().database_path
        path.parent.mkdir(parents=True, exist_ok=True)
        _db = Database(get_settings().database_url)
    return _db


def reset_db() -> None:
    global _db
    _db = None


async def get_session() -> AsyncIterator[AsyncSession]:
    async with get_db().session_factory() as session:
        yield session


def run_migrations(url: str | None = None) -> None:
    """执行 alembic upgrade head。同步函数，在事件循环里请用 asyncio.to_thread 调用。"""
    from alembic import command
    from alembic.config import Config

    target_url = url or get_settings().database_url
    if target_url.startswith("sqlite"):
        raw = target_url.split(":///", 1)[1]
        if raw and raw != ":memory:":
            Path(raw).parent.mkdir(parents=True, exist_ok=True)

    cfg = Config(str(BACKEND_DIR / "alembic.ini"))
    cfg.attributes["configure_logger"] = False
    cfg.set_main_option("script_location", str(BACKEND_DIR / "migrations"))
    cfg.set_main_option("sqlalchemy.url", target_url.replace("%", "%%"))
    command.upgrade(cfg, "head")
