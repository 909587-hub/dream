"""模型管理接口：角色切换供应商/模型，供应商维护与连通性测试。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, ConfigDict

from app.model_config import audit_roles
from app.services.models_admin import ModelAdmin

router = APIRouter(prefix="/models", tags=["models"])


class RolePatch(BaseModel):
    model_config = ConfigDict(extra="allow")

    provider: Any = None
    model: Any = None
    api: Any = None
    temperature: Any = None


class ProviderPatch(BaseModel):
    model_config = ConfigDict(extra="allow")

    label: Any = None
    kind: Any = None
    baseUrl: Any = None
    apiKey: Any = None


def get_model_admin(request: Request) -> ModelAdmin:
    admin = getattr(request.app.state, "model_admin", None)
    if not isinstance(admin, ModelAdmin):
        raise RuntimeError("模型管理服务未初始化")
    return admin


def _payload(admin: ModelAdmin) -> dict[str, Any]:
    cfg = admin.load_config()
    return {"models": admin.view(cfg), "roles": audit_roles(cfg)}


@router.get("")
def get_models(admin: ModelAdmin = Depends(get_model_admin)) -> dict[str, Any]:
    return admin.view()


@router.put("/roles/{name}")
def update_role(
    name: str, body: RolePatch, admin: ModelAdmin = Depends(get_model_admin)
) -> dict[str, Any]:
    admin.update_role(name, body.model_dump())
    return _payload(admin)


@router.put("/providers/{name}")
def save_provider(
    name: str, body: ProviderPatch, admin: ModelAdmin = Depends(get_model_admin)
) -> dict[str, Any]:
    admin.save_provider(name, body.model_dump())
    return _payload(admin)


@router.delete("/providers/{name}")
def delete_provider(name: str, admin: ModelAdmin = Depends(get_model_admin)) -> dict[str, Any]:
    admin.delete_provider(name)
    return _payload(admin)


@router.post("/providers/{name}/test")
async def test_provider(name: str, admin: ModelAdmin = Depends(get_model_admin)) -> dict[str, Any]:
    return await admin.test_provider(name)
