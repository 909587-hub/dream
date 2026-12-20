"""能力与健康检查接口。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.model_config import audit_roles, get_config
from app.pipeline.cover import style_list
from app.pipeline.layout import theme_list
from app.services.search_status import search_status

router = APIRouter()


@router.get("/health")
def health() -> dict[str, Any]:
    cfg = get_config()
    return {
        "roles": audit_roles(cfg),
        "search": search_status(cfg),
        "themes": theme_list(),
        "coverStyles": style_list(),
        "imagePolicy": cfg.imagePolicy.model_dump(exclude_none=True),
    }
