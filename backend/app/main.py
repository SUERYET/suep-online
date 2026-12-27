# SPDX-License-Identifier: GPL-3.0-only
# SUEP Online - https://github.com/sueryet/suep-online
# Free open-source software for personal student use. Preserve LICENSE, attribution,
# and anti-resale notices; any redistributed modification must remain GPL-3.0-only.

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response

from app.api.auth import router as auth_router
from app.api.events import router as events_router
from app.api.network import router as network_router
from app.api.settings import router as settings_router
from app.api.vpn import router as vpn_router
from app.core.config import settings
from app.core.state import app_state
from app.modules.academic.router import router as academic_router
from app.modules.course_selector.mock_eams import mock_control_router, mock_eams_router
from app.modules.course_selector.models import recover_interrupted_state
from app.modules.course_selector.router import router as course_selector_router


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    db_engine = app_state.ensure_db()
    recovery = recover_interrupted_state(db_engine)
    app_state.selector_engine.recovered_items = recovery["recovered_items"]
    if recovery["recovered_items"] > 0 or recovery["interrupted_runs"] > 0:
        app_state.event_bus.publish(
            "selector",
            "warn",
            f"启动断点恢复：已将 {recovery['recovered_items']} 门未完成课程恢复为待抢，"
            f"标记 {recovery['interrupted_runs']} 条中断记录",
        )
    app_state.event_bus.publish(
        "system",
        "info",
        f"{settings.app_name} {settings.phase} 后端已启动（127.0.0.1:{settings.port}）",
    )
    try:
        yield
    finally:
        await app_state.selector_engine.stop()
        await app_state.vpn_manager.stop()


app = FastAPI(
    title=settings.app_name,
    version=settings.version,
    docs_url="/api/docs",
    openapi_url="/api/openapi.json",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def disable_html_cache(request: Request, call_next) -> Response:
    response: Response = await call_next(request)
    if "text/html" in response.headers.get("content-type", ""):
        response.headers["Cache-Control"] = "no-cache"
    return response


@app.get("/api/health", tags=["system"])
async def health_check() -> dict[str, object]:
    """Return service health and local isolation status."""
    return {
        "status": "ok",
        "app": settings.app_name,
        "version": settings.version,
        "phase": settings.phase,
        "host": settings.host,
        "port": settings.port,
        "vpn_socks_port": app_state.vpn_manager.bind_port,
        "vpn_binary_found": settings.vpn_binary_path.is_file(),
        "vpn_state": app_state.vpn_manager.state.value,
        "serving_static_ui": settings.frontend_dist_path.is_dir(),
        "timestamp": datetime.now(UTC).isoformat(),
    }


app.include_router(vpn_router)
app.include_router(network_router)
app.include_router(auth_router)
app.include_router(events_router)
app.include_router(settings_router)
app.include_router(course_selector_router)
app.include_router(academic_router)
app.include_router(mock_eams_router)
app.include_router(mock_control_router)

# Mount built frontend assets after all /api routes so API paths are never shadowed.
if settings.frontend_dist_path.is_dir():
    app.mount(
        "/",
        StaticFiles(directory=settings.frontend_dist_path, html=True),
        name="frontend",
    )
