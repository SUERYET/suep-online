import json

from app.core.events import EventBus


async def test_event_bus_publish_recent_and_sse_replay() -> None:
    bus = EventBus(max_history=3)
    bus.publish("vpn", "info", "m1")
    bus.publish("network", "success", "m2")
    bus.publish("auth", "warn", "m3")
    bus.publish("system", "error", "m4")

    recent = bus.recent(limit=10)
    assert [e.message for e in recent] == ["m2", "m3", "m4"]
    assert [e.message for e in bus.recent(limit=10, channel="auth")] == ["m3"]

    gen = bus.subscribe(replay_last=2, heartbeat_seconds=0.5)
    chunk1 = await anext(gen)
    chunk2 = await anext(gen)
    assert chunk1.startswith("id: 3\nevent: log\ndata: ")
    payload1 = json.loads(chunk1.split("data: ", 1)[1])
    assert payload1["message"] == "m3"
    assert "m4" in chunk2

    bus.publish("vpn", "success", "live-msg")
    chunk3 = await anext(gen)
    assert "live-msg" in chunk3
    await gen.aclose()
