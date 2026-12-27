from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.state import app_state

router = APIRouter(prefix="/api/vpn", tags=["vpn"])


class VpnStartRequest(BaseModel):
    username: str = Field(default="", description="校园统一身份认证学号")
    password: str = Field(default="", description="校园统一身份认证密码（仅内存传递）")
    server: str | None = Field(default=None, description="VPN 网关地址")
    bind_port: int | None = Field(default=None, ge=1024, le=65535, description="本地 SOCKS5 端口")
    remember: bool = Field(default=False, description="连接成功后使用 Windows DPAPI 加密保存凭据")


@router.get("/status")
async def get_vpn_status() -> dict[str, Any]:
    return app_state.vpn_manager.status()


@router.post("/start")
async def start_vpn(payload: VpnStartRequest) -> dict[str, Any]:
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

    try:
        result = await app_state.vpn_manager.start(
            username=resolved_username,
            password=resolved_password,
            server=payload.server,
            bind_port=payload.bind_port,
        )
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if (
        result.get("state") == "connected"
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


@router.post("/stop")
async def stop_vpn() -> dict[str, Any]:
    return await app_state.vpn_manager.stop()
