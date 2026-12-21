"""首页选题推荐接口：按行业实时检索最新动态，推荐可写的选题。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends
from pydantic import BaseModel

from app.api.deps import enforce_rate_limit
from app.errors import BadRequestError
from app.pipeline import topics as topics_pipeline

router = APIRouter(prefix="/topics", tags=["topics"])


class TopicSuggestRequest(BaseModel):
    industry: str = ""


@router.post("/suggest")
async def suggest_topics(
    body: TopicSuggestRequest,
    _rate: None = Depends(enforce_rate_limit),
) -> dict[str, Any]:
    try:
        return await topics_pipeline.run_topic_suggest(industry=body.industry)
    except ValueError as e:
        raise BadRequestError(str(e) or "请求参数不合法") from e
