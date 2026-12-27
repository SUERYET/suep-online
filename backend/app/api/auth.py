from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from app.core.db import get_active_profile
from app.core.http_client import resolve_proxy_url
from app.core.state import app_state

router = APIRouter(prefix="/api/auth", tags=["auth"])


class PlaywrightLoginRequest(BaseModel):
    username: str = Field(default="")
    password: str = Field(default="")
    headless: bool = True
    timeout_sec: int = Field(default=30, ge=5, le=120)
    remember: bool = False


class CredentialSaveRequest(BaseModel):
    username: str = Field(..., min_length=1)
    password: str = Field(..., min_length=1)


class CookieImportRequest(BaseModel):
    cookie: str = Field(..., min_length=1)
    username: str | None = None


class ActivateProfileRequest(BaseModel):
    profile_id: str | None = None


@router.get("/status")
async def get_auth_status() -> dict[str, Any]:
    return app_state.auth_manager.status()


@router.get("/desktop-cookies")
async def get_desktop_cookies(request: Request) -> dict[str, Any]:
    client_host = request.client.host if request.client is not None else ""
    if client_host not in ("127.0.0.1", "::1") or request.headers.get("x-suep-desktop") != "1":
        raise HTTPException(status_code=403, detail="Forbidden")

    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    cookies = app_state.auth_manager.get_cookies()
    return {
        "cookies": cookies,
        "jw_base_url": profile.jw_base_url,
        "authenticated": bool(cookies),
    }


@router.get("/credentials")
async def get_credential_metadata() -> dict[str, Any]:
    return app_state.credential_store.get_metadata()


@router.post("/credentials")
async def save_credentials(payload: CredentialSaveRequest) -> dict[str, Any]:
    try:
        meta = app_state.credential_store.save(payload.username, payload.password)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    app_state.event_bus.publish(
        "auth",
        "info",
        "已使用 Windows 系统加密（DPAPI）保存本地凭据",
    )
    return meta


@router.delete("/credentials")
async def delete_credentials() -> dict[str, Any]:
    app_state.credential_store.clear()
    app_state.event_bus.publish("auth", "info", "已清除本机保存的加密凭据")
    return app_state.credential_store.get_metadata()


@router.post("/login")
async def login_with_playwright(payload: PlaywrightLoginRequest) -> dict[str, Any]:
    resolved_username = payload.username.strip()
    resolved_password = payload.password
    if not resolved_password:
        saved = app_state.credential_store.load_secret()
        if saved is not None:
            saved_user, saved_pass = saved
            if not resolved_username:
                resolved_username = saved_user
            resolved_password = saved_pass
    if not resolved_username or not resolved_password:
        raise HTTPException(status_code=400, detail="请输入学号和密码（或先保存本机加密凭据）")

    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    result = await app_state.auth_manager.login_with_playwright(
        username=resolved_username,
        password=resolved_password,
        ids_login_url=profile.ids_login_url,
        jw_base_url=profile.jw_base_url,
        proxy_url=proxy_url,
        headless=payload.headless,
        timeout_sec=payload.timeout_sec,
    )
    if (
        result.get("ok")
        and payload.remember
        and payload.password
        and app_state.credential_store.is_supported()
    ):
        try:
            app_state.credential_store.save(resolved_username, resolved_password)
            app_state.event_bus.publish(
                "auth",
                "info",
                "已使用 Windows 系统加密（DPAPI）保存本地凭据",
            )
        except (ValueError, RuntimeError):
            pass
    return result


@router.post("/cookie")
async def import_cookie(payload: CookieImportRequest) -> dict[str, Any]:
    try:
        return app_state.auth_manager.import_cookie(
            raw_cookie=payload.cookie,
            username=payload.username,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/verify")
async def verify_auth_session() -> dict[str, Any]:
    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    result = await app_state.auth_manager.verify_session(
        jw_base_url=profile.jw_base_url,
        proxy_url=proxy_url,
    )
    result["status"] = app_state.auth_manager.status()
    return result


@router.post("/activate-profile")
async def activate_eams_profile(payload: ActivateProfileRequest) -> dict[str, Any]:
    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    pid = (payload.profile_id or profile.default_profile_id or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="请填写选课轮次 profileId")

    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    result = await app_state.auth_manager.activate_eams_profile(
        jw_base_url=profile.jw_base_url,
        profile_id=pid,
        proxy_url=proxy_url,
    )
    result["status"] = app_state.auth_manager.status()
    return result


@router.post("/logout")
async def logout_auth() -> dict[str, Any]:
    return app_state.auth_manager.logout()
