from typing import Annotated, Any

from fastapi import APIRouter, Query
from fastapi.responses import StreamingResponse

from app.core.events import EventChannel
from app.core.state import app_state

router = APIRouter(prefix="/api/events", tags=["events"])


@router.get("/recent")
async def get_recent_events(
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    channel: Annotated[EventChannel | None, Query()] = None,
) -> list[dict[str, Any]]:
    return [item.model_dump() for item in app_state.event_bus.recent(limit=limit, channel=channel)]


@router.get("/stream")
async def stream_events(
    replay: Annotated[int, Query(ge=0, le=200)] = 50,
) -> StreamingResponse:
    return StreamingResponse(
        app_state.event_bus.subscribe(replay_last=replay),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
