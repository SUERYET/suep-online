import asyncio
import json
from collections import deque
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel

EventChannel = Literal["vpn", "network", "auth", "selector", "system"]
EventLevel = Literal["info", "success", "warn", "error"]


class EventRecord(BaseModel):
    """Structured event emitted over SSE and kept in a bounded ring buffer."""

    id: int
    timestamp: str
    channel: EventChannel
    level: EventLevel
    message: str
    data: dict[str, Any] | None = None


def format_sse_event(record: EventRecord) -> str:
    payload = json.dumps(record.model_dump(), ensure_ascii=False)
    return f"id: {record.id}\nevent: log\ndata: {payload}\n\n"


def _enqueue_nowait(queue: asyncio.Queue[EventRecord], record: EventRecord) -> None:
    if queue.full():
        try:
            queue.get_nowait()
        except asyncio.QueueEmpty:
            pass
    try:
        queue.put_nowait(record)
    except asyncio.QueueFull:
        pass


class EventBus:
    """Thread-safe in-memory pub/sub bus for streaming real-time backend logs via SSE."""

    def __init__(self, max_history: int = 200, subscriber_queue_size: int = 200) -> None:
        self._counter = 0
        self._history: deque[EventRecord] = deque(maxlen=max_history)
        self._subscribers: set[tuple[asyncio.AbstractEventLoop, asyncio.Queue[EventRecord]]] = set()
        self._subscriber_queue_size = subscriber_queue_size

    def publish(
        self,
        channel: EventChannel,
        level: EventLevel,
        message: str,
        data: dict[str, Any] | None = None,
    ) -> EventRecord:
        self._counter += 1
        record = EventRecord(
            id=self._counter,
            timestamp=datetime.now(UTC).isoformat(),
            channel=channel,
            level=level,
            message=message,
            data=data,
        )
        self._history.append(record)

        for sub_loop, queue in list(self._subscribers):
            if sub_loop.is_closed():
                self._subscribers.discard((sub_loop, queue))
                continue
            try:
                sub_loop.call_soon_threadsafe(_enqueue_nowait, queue, record)
            except RuntimeError:
                self._subscribers.discard((sub_loop, queue))

        return record

    def recent(
        self,
        limit: int = 50,
        channel: EventChannel | None = None,
    ) -> list[EventRecord]:
        items = list(self._history)
        if channel is not None:
            items = [item for item in items if item.channel == channel]
        if limit <= 0:
            return []
        return items[-limit:]

    async def subscribe(
        self,
        replay_last: int = 50,
        heartbeat_seconds: float = 15.0,
    ) -> AsyncIterator[str]:
        loop = asyncio.get_running_loop()
        queue: asyncio.Queue[EventRecord] = asyncio.Queue(maxsize=self._subscriber_queue_size)
        entry = (loop, queue)
        self._subscribers.add(entry)
        try:
            for record in self.recent(limit=replay_last):
                yield format_sse_event(record)

            while True:
                try:
                    record = await asyncio.wait_for(queue.get(), timeout=heartbeat_seconds)
                    yield format_sse_event(record)
                except TimeoutError:
                    yield ": heartbeat\n\n"
        finally:
            self._subscribers.discard(entry)


event_bus = EventBus()
