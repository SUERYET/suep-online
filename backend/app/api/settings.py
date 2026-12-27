from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.core.db import get_app_settings, update_app_settings
from app.core.notify import send_webhook_notification
from app.core.state import app_state

router = APIRouter(prefix="/api/settings", tags=["settings"])


class AppSettingsUpdateRequest(BaseModel):
    webhook_url: str | None = None
    webhook_enabled: bool | None = None
    default_interval_ms: int | None = Field(default=None, ge=1000, le=60000)
    default_jitter_ms: int | None = Field(default=None, ge=0, le=5000)


class TestWebhookRequest(BaseModel):
    webhook_url: str | None = None


@router.get("")
async def api_get_settings() -> dict[str, Any]:
    engine = app_state.ensure_db()
    return get_app_settings(engine)


@router.patch("")
async def api_update_settings(payload: AppSettingsUpdateRequest) -> dict[str, Any]:
    engine = app_state.ensure_db()
    try:
        updated = update_app_settings(engine, payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    app_state.event_bus.publish("system", "info", "已更新应用偏好设置")
    return updated


@router.post("/test-webhook")
async def api_test_webhook(payload: TestWebhookRequest) -> dict[str, Any]:
    engine = app_state.ensure_db()
    current = get_app_settings(engine)
    target_url = (payload.webhook_url or current["webhook_url"]).strip()
    ok, message = await send_webhook_notification(
        webhook_url=target_url,
        title="SUEP Online 测试通知",
        content="如果你看到这条消息，说明 Webhook 通知通道已配置成功！",
    )
    app_state.event_bus.publish("system", "success" if ok else "warn", f"Webhook 测试：{message}")
    return {"ok": ok, "message": message}
