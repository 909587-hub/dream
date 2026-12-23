from __future__ import annotations

import sqlite3

from app.db import run_migrations


def test_migrations_create_all_tables_and_are_idempotent(tmp_path):
    db_file = tmp_path / "m.db"
    url = f"sqlite+aiosqlite:///{db_file}"
    run_migrations(url)
    run_migrations(url)  # 重复执行不报错

    with sqlite3.connect(db_file) as conn:
        tables = {
            row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")
        }
    assert {
        "projects",
        "artifacts",
        "jobs",
        "job_events",
        "skill_runs",
        "assets",
        "usage",
        "alembic_version",
    } <= tables
