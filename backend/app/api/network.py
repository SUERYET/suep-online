from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.db import (
    activate_profile,
    create_profile,
    delete_profile,
    get_active_profile,
    list_profiles,
    update_profile,
)
from app.core.network import probe_network
from app.core.state import app_state

router = APIRouter(prefix="/api", tags=["network"])


class ProfileCreateRequest(BaseModel):
    key: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=100)
    jw_base_url: str = Field(..., min_length=1)
    ids_login_url: str = ""
    default_profile_id: str = ""
    use_vpn: bool = True
    is_mock: bool = False


class ProfileUpdateRequest(BaseModel):
    name: str | None = None
    jw_base_url: str | None = None
    ids_login_url: str | None = None
    default_profile_id: str | None = None
    use_vpn: bool | None = None
    is_mock: bool | None = None


@router.post("/network/probe")
async def run_network_probe() -> dict[str, Any]:
    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    result = await probe_network(
        profile=profile,
        vpn_connected=app_state.vpn_manager.is_connected,
        vpn_socks_url=app_state.vpn_manager.socks_url,
        timeout_sec=settings.http_probe_timeout,
        bus=app_state.event_bus,
    )
    app_state.last_probe = result
    return result


@router.get("/network/last-probe")
async def get_last_probe() -> dict[str, Any] | None:
    return app_state.last_probe


@router.get("/profiles")
async def api_list_profiles() -> list[dict[str, Any]]:
    engine = app_state.ensure_db()
    return [profile.model_dump() for profile in list_profiles(engine)]


@router.post("/profiles", status_code=201)
async def api_create_profile(payload: ProfileCreateRequest) -> dict[str, Any]:
    engine = app_state.ensure_db()
    try:
        profile = create_profile(engine, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    app_state.event_bus.publish("network", "info", f"已新增通道配置：{profile.name}")
    return profile.model_dump()


@router.patch("/profiles/{profile_id}")
async def api_update_profile(profile_id: int, payload: ProfileUpdateRequest) -> dict[str, Any]:
    engine = app_state.ensure_db()
    try:
        profile = update_profile(engine, profile_id, payload.model_dump(exclude_unset=True))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    app_state.event_bus.publish("network", "info", f"已更新通道配置：{profile.name}")
    return profile.model_dump()


@router.post("/profiles/{profile_id}/activate")
async def api_activate_profile(profile_id: int) -> dict[str, Any]:
    engine = app_state.ensure_db()
    try:
        profile = activate_profile(engine, profile_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    app_state.event_bus.publish("network", "info", f"已切换当前通道：{profile.name}")
    return profile.model_dump()


@router.delete("/profiles/{profile_id}")
async def api_delete_profile(profile_id: int) -> dict[str, Any]:
    engine = app_state.ensure_db()
    try:
        delete_profile(engine, profile_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    app_state.event_bus.publish("network", "info", f"已删除自定义通道 #{profile_id}")
    return {"ok": True, "deleted_id": profile_id}
