from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from app.models import Artifact, Project
from app.services import projects as project_service
from app.services.importer import import_projects

OLD_PROJECT: dict[str, Any] = {
    "id": "pold0001",
    "topic": "旧项目选题",
    "notes": "备注",
    "requirements": {"words": 2500, "style": "克制", "extra": ""},
    "createdAt": "2026-01-02T03:04:05.000Z",
    "updatedAt": "2026-01-03T03:04:05.000Z",
    "step": 2,
    "research": {"sources": [{"title": "来源", "url": "https://x.test"}]},
    "outline": {"title": "旧大纲", "sections": []},
    "article": {"title": "旧正文", "words": 2300, "sections": []},
    "illustrations": None,
    "layout": None,
    "cover": None,
}


def _write(dir_: Path, name: str, data: Any) -> None:
    (dir_ / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


async def test_import_old_project_json(database: Any, tmp_path: Path):
    _write(tmp_path, "pold0001.json", OLD_PROJECT)
    _write(tmp_path, "broken.json", {"topic": ""})

    report = await import_projects(database.session_factory, tmp_path)
    assert report["total"] == 2
    assert report["imported"] == 1
    assert report["failed"][0]["file"] == "broken.json"

    async with database.session_factory() as session:
        project = await session.get(Project, "pold0001")
        assert project is not None
        assert project.topic == "旧项目选题"
        assert project.requirements["words"] == 2500

        detail = await project_service.project_detail(session, "pold0001")
        assert detail["topic"] == "旧项目选题"
        assert detail["research"] == OLD_PROJECT["research"]
        assert detail["outline"] == OLD_PROJECT["outline"]
        assert detail["article"] == OLD_PROJECT["article"]
        assert detail["illustrations"] is None
        assert detail["step"] == 3
        assert detail["createdAt"] == "2026-01-02T03:04:05Z"

        arts = (await session.execute(_select_artifacts())).scalars().all()
        assert {(a.step, a.version) for a in arts} == {
            ("research", 1),
            ("outline", 1),
            ("content", 1),
        }

        listed = await project_service.list_projects(session)
        assert listed[0]["title"] == "旧大纲"
        assert listed[0]["words"] == 2300
        assert listed[0]["step"] == 3

    # 再导入一次：默认跳过已存在项目
    again = await import_projects(database.session_factory, tmp_path)
    assert again["skipped"] == 1

    # overwrite：更新字段并替换产物
    updated = {**OLD_PROJECT, "topic": "改名后的选题", "outline": {"title": "新大纲"}}
    _write(tmp_path, "pold0001.json", updated)
    over = await import_projects(database.session_factory, tmp_path, overwrite=True)
    assert over["imported"] == 1
    async with database.session_factory() as session:
        detail = await project_service.project_detail(session, "pold0001")
        assert detail["topic"] == "改名后的选题"
        assert detail["outline"] == {"title": "新大纲"}
        arts = (await session.execute(_select_artifacts())).scalars().all()
        assert len(arts) == 3


def _select_artifacts() -> Any:
    from sqlalchemy import select

    return select(Artifact).where(Artifact.project_id == "pold0001")


async def test_import_missing_dir_is_empty_report(database: Any, tmp_path: Path):
    report = await import_projects(database.session_factory, tmp_path / "nope")
    assert report == {"total": 0, "imported": 0, "skipped": 0, "failed": []}
