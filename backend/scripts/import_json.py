#!/usr/bin/env python3
"""把旧版 data/projects/*.json 导入 SQLite。

用法：
  backend/.venv/bin/python backend/scripts/import_json.py [--source DIR] [--overwrite]
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app.db import init_db, reset_db, run_migrations  # noqa: E402
from app.services.importer import import_projects  # noqa: E402
from app.settings import get_settings  # noqa: E402


async def _run(source: Path, overwrite: bool) -> dict:
    settings = get_settings()
    await asyncio.to_thread(run_migrations, settings.database_url)
    db = init_db(settings.database_url)
    try:
        return await import_projects(db.session_factory, source, overwrite=overwrite)
    finally:
        await db.dispose()
        reset_db()


def main() -> int:
    parser = argparse.ArgumentParser(description="把旧版 data/projects/*.json 导入 SQLite")
    parser.add_argument(
        "--source",
        type=Path,
        default=None,
        help="旧项目 JSON 目录（默认 data/projects）",
    )
    parser.add_argument("--overwrite", action="store_true", help="覆盖已存在的项目")
    args = parser.parse_args()

    source = args.source or (get_settings().data_dir / "projects")
    report = asyncio.run(_run(source, args.overwrite))
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 1 if report["failed"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
