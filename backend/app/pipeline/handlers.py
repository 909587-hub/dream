"""六个步骤的任务 handler：从数据库读上游产物，调用流水线，返回本步产物。

导入本模块即完成注册（app.main 启动时导入）。
"""

from __future__ import annotations

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Project
from app.pipeline import content as content_pipeline
from app.pipeline import cover as cover_pipeline
from app.pipeline import illustrate as illustrate_pipeline
from app.pipeline import layout as layout_pipeline
from app.pipeline import outline as outline_pipeline
from app.pipeline import research as research_pipeline
from app.pipeline.article_types import normalize_article_type
from app.pipeline.author import author_context, with_author_override
from app.pipeline.common import report
from app.pipeline.content import build_author_context
from app.services.artifacts import current_fields, save_artifact
from app.workers.context import JobContext
from app.workers.registry import register_handler


async def _load(session: AsyncSession, project_id: str) -> tuple[Project, dict[str, Any]]:
    project = await session.get(Project, project_id)
    if project is None:
        raise ValueError(f"项目 {project_id} 不存在")
    arts = await current_fields(session, project_id)
    return project, arts


async def handle_research(ctx: JobContext) -> dict[str, Any]:
    async with ctx.session_factory() as session:
        project, arts = await _load(session, ctx.project_id)
        topic, notes = project.topic, project.notes
        requirements = with_author_override(project.requirements, ctx.params)
        notes = "\n".join(filter(None, [notes, requirements.get("extra")])) + author_context(
            requirements
        )
        existing = arts.get("research")
    mode = ctx.params.get("mode")
    if mode == "gaps":
        raw_gaps = ctx.params.get("gaps")
        gaps = (
            [str(g) for g in raw_gaps if str(g).strip()]
            if isinstance(raw_gaps, list)
            else None
        )
        return await research_pipeline.supplement_gaps(
            topic, notes, existing, gaps, on_progress=ctx.emit
        )
    if mode == "manual":
        return await research_pipeline.add_manual_source(
            topic, notes, existing, ctx.params.get("manual"), on_progress=ctx.emit
        )
    brief = ctx.params.get("brief")
    if brief is not None:
        if (
            not isinstance(brief, dict)
            or any(
                key not in research_pipeline.BRIEF_FIELDS
                or not isinstance(value, str)
                or len(value) > 800
                for key, value in brief.items()
            )
            or not brief.get("theme", "").strip()
        ):
            raise ValueError("请填写有效的文章主题")
        return await research_pipeline.run_research(
            topic, notes, on_progress=ctx.emit, confirmed=brief
        )
    return await research_pipeline.run_research(topic, notes, on_progress=ctx.emit)


async def handle_outline(ctx: JobContext) -> dict[str, Any]:
    async with ctx.session_factory() as session:
        project, arts = await _load(session, ctx.project_id)
        topic = project.topic
        requirements = dict(project.requirements or {})
        if project.notes:
            requirements["notes"] = project.notes
        requirements = with_author_override(requirements, ctx.params)
        if ctx.params.get("articleType"):
            requirements["articleType"] = normalize_article_type(ctx.params.get("articleType"))
        research = arts.get("research")
    await report(ctx.emit, {"stage": "outline", "message": "正在生成大纲…"})
    return await outline_pipeline.run_outline(topic, research, requirements)


async def handle_content(ctx: JobContext) -> dict[str, Any]:
    async with ctx.session_factory() as session:
        project, arts = await _load(session, ctx.project_id)
        requirements = with_author_override(project.requirements, ctx.params)
        context = build_author_context(project.topic, project.notes, requirements)
    outline = arts.get("outline")
    if not outline:
        raise ValueError("请先生成大纲")
    outline = {**outline, "authorContext": context}
    return await content_pipeline.run_content(outline, arts.get("research"), on_progress=ctx.emit)


async def handle_illustrate(ctx: JobContext) -> dict[str, Any]:
    async with ctx.session_factory() as session:
        _project, arts = await _load(session, ctx.project_id)
    article = arts.get("article")
    if not article:
        raise ValueError("请先生成正文")
    return await illustrate_pipeline.run_illustrate(
        article,
        arts.get("outline"),
        on_progress=ctx.emit,
        verify=ctx.params.get("verify", True),
        sources=(arts.get("research") or {}).get("sources"),
        images=(arts.get("research") or {}).get("images"),
        previous=arts.get("illustrations"),
        options=ctx.params,
    )


async def handle_cover(ctx: JobContext) -> dict[str, Any]:
    async with ctx.session_factory() as session:
        _project, arts = await _load(session, ctx.project_id)
    article = arts.get("article")
    if not article:
        raise ValueError("请先生成正文")

    raw_options = ctx.params.get("options")
    options = raw_options if isinstance(raw_options, dict) else dict(ctx.params)

    outline = arts.get("outline") if isinstance(arts.get("outline"), dict) else {}
    cover = await cover_pipeline.run_cover(
        article,
        arts.get("illustrations"),
        options,
        on_progress=ctx.emit,
        research=arts.get("research"),
        article_type=str(outline.get("articleType") or ""),
    )

    # 封面定了，若已排版则按新封面重排一次（保留原主题），让预览带上封面
    existing_layout = arts.get("layout")
    if isinstance(existing_layout, dict):
        chosen = next(
            (v for v in cover.get("variants") or [] if v.get("id") == cover.get("chosenId")),
            None,
        )
        new_layout = layout_pipeline.run_layout(
            article,
            arts.get("illustrations"),
            arts.get("research"),
            chosen,
            {**existing_layout.get("options", {}), "theme": existing_layout.get("theme")},
        )
        async with ctx.session_factory() as session:
            await save_artifact(
                session, ctx.project_id, "layout", new_layout, invalidate_downstream=False
            )
            await session.commit()

    return cover


HANDLERS: dict[str, Any] = {
    "research": handle_research,
    "outline": handle_outline,
    "content": handle_content,
    "illustrate": handle_illustrate,
    "cover": handle_cover,
}


def register_default_handlers() -> None:
    for step, handler in HANDLERS.items():
        register_handler(step, handler)


register_default_handlers()
