"""同步接口：保存大纲、排版、换图、选封面、导出与预览。"""

from __future__ import annotations

import base64
import copy
import mimetypes
import re
from io import BytesIO
from typing import Any
from urllib.parse import quote, unquote
from uuid import uuid4

from fastapi import APIRouter, Depends, Request
from fastapi.responses import HTMLResponse, Response
from PIL import Image
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.concurrency import run_in_threadpool

from app.api.deps import enforce_rate_limit
from app.db import get_session
from app.errors import BadRequestError, NotFoundError
from app.models import Project
from app.pipeline.content import article_markdown, count_words
from app.pipeline.illustrate import research_image_candidate
from app.pipeline.layout import render_wechat_html, run_layout, wrap_wechat_html
from app.pipeline.outline import normalize_outline
from app.pipeline.research import BRIEF_FIELDS, preview_brief
from app.services import artifacts as artifact_service
from app.services.projects import project_detail
from app.settings import get_settings

router = APIRouter(tags=["pipeline"])


class OutlineSaveRequest(BaseModel):
    outline: dict[str, Any] = Field(default_factory=dict)


class ArticleSaveRequest(BaseModel):
    article: dict[str, Any] = Field(default_factory=dict)


class LayoutRequest(BaseModel):
    options: dict[str, Any] = Field(default_factory=dict)


class ChooseImageRequest(BaseModel):
    candidateId: str | None = None
    locked: bool | None = None


class GalleryImageRequest(BaseModel):
    imageUrl: str


class CaptionRequest(BaseModel):
    candidateId: str
    caption: str = ""


class ChooseCoverRequest(BaseModel):
    variantId: str | None = None


async def _load(session: AsyncSession, project_id: str) -> tuple[Project, dict[str, Any]]:
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError(f"项目 {project_id} 不存在")
    arts = await artifact_service.current_fields(session, project_id)
    return project, arts


def _chosen_cover(cover: Any) -> dict[str, Any] | None:
    if not isinstance(cover, dict):
        return None
    chosen_id = cover.get("chosenId")
    return next((v for v in cover.get("variants") or [] if v.get("id") == chosen_id), None)


def _attachment_name(project: Project, arts: dict[str, Any], ext: str) -> str:
    outline = arts.get("outline")
    title = (outline.get("title") if isinstance(outline, dict) else None) or project.topic
    return quote(str(title), safe="!'()*-._~") + ext


_ASSET_SRC_RE = re.compile(r'(src=")/assets/([^"]+)"')
_MD_ASSET_RE = re.compile(r"(\]\(/assets/)([^)]+)\)")


def _local_asset_data_uri(name: str) -> str | None:
    """把 data/assets 下的本地图片转成 data URI，供离线导出的 HTML/Markdown 使用。"""
    assets_dir = (get_settings().data_dir / "assets").resolve()
    clean = unquote(name).split("?", 1)[0].split("#", 1)[0]
    path = (assets_dir / clean).resolve()
    try:
        path.relative_to(assets_dir)
    except ValueError:
        return None
    if not path.is_file():
        return None
    mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    payload = base64.b64encode(path.read_bytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


def _inline_local_assets_html(html: str) -> str:
    def replace(match: re.Match[str]) -> str:
        uri = _local_asset_data_uri(match.group(2))
        return f'{match.group(1)}{uri}"' if uri else match.group(0)

    return _ASSET_SRC_RE.sub(replace, html)


def _inline_local_assets_markdown(markdown: str) -> str:
    def replace(match: re.Match[str]) -> str:
        uri = _local_asset_data_uri(match.group(2))
        return f"{match.group(1)}{uri})" if uri else match.group(0)

    return _MD_ASSET_RE.sub(replace, markdown)


# ---------- 第 2 步：保存前端编辑后的大纲 ----------


@router.post("/projects/{project_id}/brief/preview", dependencies=[Depends(enforce_rate_limit)])
async def plan_brief(
    project_id: str, body: dict[str, str], session: AsyncSession = Depends(get_session)
) -> dict:
    project, _ = await _load(session, project_id)
    topic = body.get("topic", "").strip() or project.topic
    extra = (project.requirements or {}).get("extra")
    notes = "\n".join(filter(None, [body.get("notes", ""), extra]))
    await session.rollback()
    try:
        return {"brief": await preview_brief(topic, notes)}
    except ValueError as exc:
        raise BadRequestError(str(exc)) from exc


@router.put("/projects/{project_id}/brief")
async def save_brief(
    project_id: str, body: dict[str, str], session: AsyncSession = Depends(get_session)
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    if not arts.get("research") or not body.get("theme", "").strip():
        raise BadRequestError("请先搜集资料并填写搜集主题")
    if any(key not in BRIEF_FIELDS or len(value) > 800 for key, value in body.items()):
        raise BadRequestError("搜集方向字段不正确或超过800字")
    research = {**arts["research"], "brief": {key: value.strip() for key, value in body.items()}}
    await artifact_service.save_artifact(
        session, project_id, "research", research, invalidate_downstream=False
    )
    await session.commit()
    return {"project": await project_detail(session, project_id)}


@router.put("/projects/{project_id}/outline")
async def save_outline(
    project_id: str,
    body: OutlineSaveRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    await _load(session, project_id)
    try:
        outline = await normalize_outline(body.outline)
    except ValueError as e:
        raise BadRequestError(str(e)) from e
    await artifact_service.save_artifact(session, project_id, "outline", outline)
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 3 步：保存前端编辑后的正文 ----------

_HEADING_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_MAX_SECTION_MARKDOWN = 300_000
_MAX_HEADING = 200


@router.put("/projects/{project_id}/article")
async def save_article(
    project_id: str,
    body: ArticleSaveRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    current = arts.get("article")
    if not isinstance(current, dict):
        raise BadRequestError("还没有正文")

    incoming = body.article.get("sections")
    if not isinstance(incoming, list) or not incoming:
        raise BadRequestError("正文不能为空")

    updates: dict[str, dict[str, Any]] = {}
    for item in incoming:
        if not isinstance(item, dict):
            raise BadRequestError("章节格式不正确")
        sid = item.get("id")
        if not isinstance(sid, str) or not sid:
            raise BadRequestError("章节缺少 id")
        if sid in updates:
            raise BadRequestError(f"章节 id 重复：{sid}")
        markdown = item.get("markdown")
        if not isinstance(markdown, str):
            raise BadRequestError("章节内容必须是文本")
        md = markdown.replace("\r\n", "\n").strip()
        if not md:
            raise BadRequestError("章节内容不能为空")
        if len(md) > _MAX_SECTION_MARKDOWN:
            raise BadRequestError("章节内容过长")
        updates[sid] = {"markdown": md}

    existing_sections = [s for s in current.get("sections") or [] if isinstance(s, dict)]
    existing_ids = [str(s.get("id")) for s in existing_sections]
    unknown = sorted(set(updates) - set(existing_ids))
    if unknown:
        raise BadRequestError(f"未知章节：{', '.join(unknown)}")
    missing = [sid for sid in existing_ids if sid not in updates]
    if missing:
        raise BadRequestError(f"缺少章节：{', '.join(missing)}")

    sections: list[dict[str, Any]] = []
    for s in existing_sections:
        sid = str(s.get("id"))
        md = updates[sid]["markdown"]
        heading = str(s.get("heading") or "").strip()
        m = _HEADING_RE.match(md)
        if m:
            heading = m.group(1)[:_MAX_HEADING]
        section = dict(s)
        section["heading"] = heading
        section["markdown"] = md
        section["words"] = count_words(md)
        sections.append(section)

    article = dict(current)
    article["sections"] = sections
    intro = body.article.get("intro", current.get("intro", ""))
    if not isinstance(intro, str) or len(intro) > _MAX_SECTION_MARKDOWN:
        raise BadRequestError("前言格式或长度不正确")
    article["intro"] = intro.strip()
    article["markdown"] = article_markdown(article["intro"], sections)
    article["words"] = count_words(article["markdown"])

    # 正文改了，下游配图/排版/封面全部失效
    await artifact_service.save_artifact(session, project_id, "content", article)
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 4 步：换图 ----------


def _check_image(data: bytearray) -> tuple[str, int, int]:
    formats = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
    try:
        with Image.open(BytesIO(data), formats=list(formats)) as image:
            if image.width * image.height > 25_000_000 or getattr(image, "is_animated", False):
                raise BadRequestError("请上传不超过 2500 万像素的静态图片")
            image.load()
            # formats 已限制解码器，这里再确认一次，顺便把 format 收窄成 str
            extension = formats.get(image.format or "")
            if extension is None:
                raise ValueError(f"unexpected image format {image.format!r}")
            return extension, image.width, image.height
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError) as exc:
        raise BadRequestError("图片无法读取，请选择有效的 JPG、PNG 或 WebP 图片") from exc


@router.post("/projects/{project_id}/illustrate/{section_id}/upload")
async def upload_illustration(
    project_id: str,
    section_id: str,
    request: Request,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    data = bytearray()
    async for chunk in request.stream():
        if len(data) + len(chunk) > 10 * 1024 * 1024:
            raise BadRequestError("图片不能超过 10 MB")
        data.extend(chunk)
    extension, width, height = await run_in_threadpool(_check_image, data)
    _, arts = await _load(session, project_id)
    chapters = (arts.get("article") or {}).get("sections") or []
    chapter = next((item for item in chapters if item.get("id") == section_id), None)
    if not chapter:
        raise NotFoundError("章节不存在")
    illustrations = copy.deepcopy(arts.get("illustrations") or {"degraded": False, "note": ""})
    sections = {item["sectionId"]: item for item in illustrations.get("sections", [])}
    for item in chapters:
        sections.setdefault(
            item["id"],
            {
                "sectionId": item["id"],
                "heading": item.get("heading"),
                "query": "",
                "chosenId": None,
                "candidates": [],
            },
        )
    illustrations["sections"] = [sections[item["id"]] for item in chapters]
    section = sections[section_id]
    if section.get("locked"):
        raise BadRequestError("请先解锁当前配图")
    candidate_id = f"upload-{uuid4().hex}"
    path = get_settings().data_dir / "assets" / f"{candidate_id}.{extension}"
    section["candidates"].insert(
        0,
        {
            "id": candidate_id,
            "kind": "uploaded",
            "imageUrl": f"/assets/{path.name}",
            "width": width,
            "height": height,
            "bytes": len(data),
            "caption": "",
        },
    )
    section["chosenId"] = candidate_id
    section.pop("error", None)
    try:
        await run_in_threadpool(path.write_bytes, data)
        return await _save_illustrations(session, project_id, illustrations)
    except Exception:
        path.unlink(missing_ok=True)
        raise


@router.put("/projects/{project_id}/illustrate/{section_id}/choose")
async def choose_illustration(
    project_id: str,
    section_id: str,
    body: ChooseImageRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    illustrations = arts.get("illustrations")
    if not isinstance(illustrations, dict):
        raise NotFoundError("章节不存在")
    illustrations = copy.deepcopy(illustrations)
    sections = illustrations.get("sections") or []
    sec = next((s for s in sections if s.get("sectionId") == section_id), None)
    if sec is None:
        raise NotFoundError("章节不存在")
    if body.locked is not None:
        if body.locked and not sec.get("chosenId"):
            raise BadRequestError("请先选择图片")
        sec["locked"] = body.locked
        await artifact_service.save_artifact(
            session, project_id, "illustrate", illustrations, invalidate_downstream=False
        )
        await session.commit()
        return {"project": await project_detail(session, project_id)}
    if sec.get("locked"):
        raise BadRequestError("请先解锁当前配图")
    sec["chosenId"] = body.candidateId or None
    sec.pop("error", None)
    return await _save_illustrations(session, project_id, illustrations)


@router.put("/projects/{project_id}/illustrate/{section_id}/gallery")
async def choose_gallery_image(
    project_id: str,
    section_id: str,
    body: GalleryImageRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """从资料图库中选图：把资料图片加入当前章节候选并设为选中。"""
    _, arts = await _load(session, project_id)
    illustrations = arts.get("illustrations")
    if not isinstance(illustrations, dict):
        raise NotFoundError("章节不存在")
    illustrations = copy.deepcopy(illustrations)
    sections = illustrations.get("sections") or []
    sec = next((s for s in sections if s.get("sectionId") == section_id), None)
    if sec is None:
        raise NotFoundError("章节不存在")
    if sec.get("locked"):
        raise BadRequestError("请先解锁当前配图")
    images = (arts.get("research") or {}).get("images") or []
    image = next(
        (im for im in images if isinstance(im, dict) and im.get("imageUrl") == body.imageUrl),
        None,
    )
    if image is None:
        raise NotFoundError("资料图片不存在")
    candidate = research_image_candidate(image)
    if candidate is None:
        raise BadRequestError("图片地址不可用")
    candidates = sec.setdefault("candidates", [])
    if not any(item.get("id") == candidate["id"] for item in candidates):
        candidates.insert(0, candidate)
    sec["chosenId"] = candidate["id"]
    sec.pop("error", None)
    return await _save_illustrations(session, project_id, illustrations)


@router.put("/projects/{project_id}/illustrate/{section_id}/caption")
async def update_illustration_caption(
    project_id: str,
    section_id: str,
    body: CaptionRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    """修改某张候选配图的图注（描述）。"""
    _, arts = await _load(session, project_id)
    illustrations = arts.get("illustrations")
    if not isinstance(illustrations, dict):
        raise NotFoundError("章节不存在")
    illustrations = copy.deepcopy(illustrations)
    sections = illustrations.get("sections") or []
    sec = next((s for s in sections if s.get("sectionId") == section_id), None)
    if sec is None:
        raise NotFoundError("章节不存在")
    candidate = next(
        (c for c in sec.get("candidates") or [] if c.get("id") == body.candidateId), None
    )
    if candidate is None:
        raise NotFoundError("配图不存在")
    candidate["caption"] = body.caption.strip()[:200]
    return await _save_illustrations(session, project_id, illustrations)


async def _save_illustrations(
    session: AsyncSession, project_id: str, illustrations: dict[str, Any]
) -> dict[str, Any]:

    # 换了图，排版要重做；封面保留
    await artifact_service.save_artifact(
        session, project_id, "illustrate", illustrations, invalidate_downstream=False
    )
    await artifact_service.delete_artifacts(session, project_id, ["layout"])
    result = await project_detail(session, project_id)
    await session.commit()
    return {"project": result}


# ---------- 第 5 步：排版 ----------


@router.post("/projects/{project_id}/layout")
async def layout_project(
    project_id: str,
    body: LayoutRequest | None = None,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    article = arts.get("article")
    if not article:
        raise BadRequestError("请先生成正文")
    options = (body.options if body else None) or {}
    layout = run_layout(
        article,
        arts.get("illustrations"),
        arts.get("research"),
        _chosen_cover(arts.get("cover")),
        options,
    )
    await artifact_service.save_artifact(
        session, project_id, "layout", layout, invalidate_downstream=False
    )
    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 第 6 步：选封面 ----------


@router.put("/projects/{project_id}/cover/choose")
async def choose_cover(
    project_id: str,
    body: ChooseCoverRequest,
    session: AsyncSession = Depends(get_session),
) -> dict[str, Any]:
    _, arts = await _load(session, project_id)
    cover = arts.get("cover")
    if not isinstance(cover, dict):
        raise BadRequestError("还没有封面")
    cover = copy.deepcopy(cover)
    cover["chosenId"] = body.variantId or None
    await artifact_service.save_artifact(
        session, project_id, "cover", cover, invalidate_downstream=False
    )

    existing_layout = arts.get("layout")
    article = arts.get("article")
    if isinstance(existing_layout, dict) and article:
        new_layout = run_layout(
            article,
            arts.get("illustrations"),
            arts.get("research"),
            _chosen_cover(cover),
            {**existing_layout.get("options", {}), "theme": existing_layout.get("theme")},
        )
        await artifact_service.save_artifact(
            session, project_id, "layout", new_layout, invalidate_downstream=False
        )

    await session.commit()
    return {"project": await project_detail(session, project_id)}


# ---------- 导出与预览 ----------


@router.get("/projects/{project_id}/export.html")
async def export_html(project_id: str, session: AsyncSession = Depends(get_session)) -> Response:
    project, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    article = arts.get("article")
    if isinstance(article, dict):
        theme_key = layout.get("theme") or "clean"
        options = {**(layout.get("options") or {}), "theme": theme_key}
        body = render_wechat_html(
            article,
            arts.get("illustrations"),
            arts.get("research"),
            arts.get("cover"),
            options,
        )
        html = wrap_wechat_html(body, article.get("title"), theme_key)
    else:
        html = layout.get("html") or ""
    return Response(
        content=_inline_local_assets_html(html),
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_attachment_name(project, arts, ".html")}"'
            )
        },
    )


@router.get("/projects/{project_id}/export.md")
async def export_markdown(
    project_id: str, session: AsyncSession = Depends(get_session)
) -> Response:
    project, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    return Response(
        content=_inline_local_assets_markdown(layout.get("markdown") or ""),
        media_type="text/markdown; charset=utf-8",
        headers={
            "Content-Disposition": (
                f'attachment; filename="{_attachment_name(project, arts, ".md")}"'
            )
        },
    )


@router.get("/projects/{project_id}/preview")
async def preview(project_id: str, session: AsyncSession = Depends(get_session)) -> HTMLResponse:
    _, arts = await _load(session, project_id)
    layout = arts.get("layout")
    if not layout:
        raise BadRequestError("请先排版")
    return HTMLResponse(layout.get("html") or "")
