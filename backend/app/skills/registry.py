"""Skill 注册表：按步骤顺序列出所有 Skill，并把预览请求分派给对应模块。"""

from __future__ import annotations

from typing import Any

from app.skills import content, cover, illustrate, layout, outline, research, review, topic

SKILL_ORDER: list[str] = [
    "topic",
    "research",
    "outline",
    "content",
    "illustrate",
    "layout",
    "cover",
    "review",
]

_MODULES: dict[str, Any] = {
    "topic": topic,
    "research": research,
    "outline": outline,
    "content": content,
    "illustrate": illustrate,
    "layout": layout,
    "cover": cover,
    "review": review,
}


def list_skills() -> list[dict[str, Any]]:
    return [dict(_MODULES[key].MANIFEST) for key in SKILL_ORDER]


def get_manifest(key: str) -> dict[str, Any] | None:
    module = _MODULES.get(key)
    return dict(module.MANIFEST) if module is not None else None


def build_preview(
    key: str,
    project: Any,
    arts: dict[str, Any],
    params: dict[str, Any] | None = None,
) -> dict[str, Any]:
    module = _MODULES.get(key)
    if module is None:
        raise KeyError(key)
    return module.preview(project, arts, params or {})
