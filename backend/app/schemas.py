"""API 请求体模型。"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator

DEFAULT_STYLE = "专业、克制、有信息密度"


class AuthorProfile(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    background: str = Field(default="", max_length=1000)
    style: str = Field(default="", max_length=500)
    audience: str = Field(default="", max_length=500)
    habits: str = Field(default="", max_length=1000)
    avoid: str = Field(default="", max_length=1000)
    prompt: str = Field(default="", max_length=3000)


class RequirementsIn(BaseModel):
    brief: dict[str, str] | None = None
    author: AuthorProfile | None = None
    words: int = Field(default=2000, ge=100, le=100_000)
    style: str = DEFAULT_STYLE
    extra: str = ""
    topicMeta: dict[str, Any] | None = None


class ProjectCreate(BaseModel):
    topic: str = Field(min_length=1, max_length=500)
    notes: str = ""
    requirements: RequirementsIn = Field(default_factory=RequirementsIn)

    @field_validator("topic")
    @classmethod
    def _strip_topic(cls, v: str) -> str:
        v = v.strip()
        if not v:
            raise ValueError("选题不能为空")
        return v


class ProjectUpdate(BaseModel):
    topic: str | None = Field(default=None, min_length=1, max_length=500)
    notes: str | None = None
    requirements: RequirementsIn | None = None

    @field_validator("topic")
    @classmethod
    def _strip_topic(cls, v: str | None) -> str | None:
        if v is None:
            return None
        v = v.strip()
        if not v:
            raise ValueError("选题不能为空")
        return v


class StepRunRequest(BaseModel):
    """POST /steps/{step} 的请求体：除 idempotencyKey 外的字段都作为步骤参数透传。"""

    model_config = ConfigDict(extra="allow")

    idempotencyKey: str | None = Field(default=None, max_length=128)

    def params(self) -> dict[str, Any]:
        data = self.model_dump(exclude_none=True)
        data.pop("idempotencyKey", None)
        return data
