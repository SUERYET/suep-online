import asyncio
import socket
import threading
import time
from email.utils import formatdate
from pathlib import Path

import pytest
import uvicorn
from aiohttp import web
from fastapi import FastAPI
from sqlmodel import Session, select

from app.core.db import EndpointProfile, get_app_settings, init_db, update_app_settings
from app.core.events import EventBus
from app.core.notify import build_webhook_payload, send_webhook_notification
from app.modules.course_selector.eams_client import EamsClient, fetch_server_time_offset
from app.modules.course_selector.engine import CourseSelectorEngine, SelectorMode, SelectorState
from app.modules.course_selector.mock_eams import mock_eams_router, mock_eams_state
from app.modules.course_selector.models import (
    SelectionRun,
    WishlistItem,
    recover_interrupted_state,
)


def test_app_settings_defaults_and_validation(tmp_path: Path) -> None:
    engine = init_db(db_path=tmp_path / "settings.db")
    defaults = get_app_settings(engine)
    assert defaults["webhook_enabled"] is False
    assert defaults["default_interval_ms"] == 1200

    updated = update_app_settings(
        engine,
        {
            "webhook_enabled": True,
            "webhook_url": "https://open.feishu.cn/open-apis/bot/v2/hook/demo",
            "default_interval_ms": 1500,
            "default_jitter_ms": 400,
        },
    )
    assert updated["webhook_enabled"] is True
    assert updated["default_interval_ms"] == 1500
    assert updated["default_jitter_ms"] == 400

    with pytest.raises(ValueError, match="1000"):
        update_app_settings(engine, {"default_interval_ms": 500})

    with pytest.raises(ValueError, match="http://"):
        update_app_settings(engine, {"webhook_url": "ftp://invalid"})


def test_recover_interrupted_state(tmp_path: Path) -> None:
    engine = init_db(db_path=tmp_path / "recover.db")
    with Session(engine) as session:
        session.add(
            WishlistItem(
                profile_key="campus_default",
                election_profile_id="1776",
                course_id="999",
                course_name="测试恢复课程",
                status="running",
            )
        )
        session.add(
            SelectionRun(
                profile_key="campus_default",
                mode="sniper",
                state="running",
                started_at="2026-12-24T10:00:00+00:00",
            )
        )
        session.commit()

    result = recover_interrupted_state(engine)
    assert result == {"recovered_items": 1, "interrupted_runs": 1}

    with Session(engine) as session:
        item = session.exec(select(WishlistItem)).one()
        assert item.status == "pending"
        run = session.exec(select(SelectionRun)).one()
        assert run.state == "interrupted"
        assert run.ended_at != ""


def test_build_webhook_payload_variants() -> None:
    assert "msg_type" in build_webhook_payload("https://open.feishu.cn/hook", "T", "C")
    assert "msgtype" in build_webhook_payload("https://oapi.dingtalk.com/robot/send", "T", "C")
    assert "desp" in build_webhook_payload("https://sctapi.ftqq.com/KEY.send", "T", "C")
    assert build_webhook_payload("https://example.com/hook", "T", "C")["source"] == "SUEP Online"


async def test_send_webhook_and_server_time_sync() -> None:
    received: list[dict[str, object]] = []
    app = web.Application()

    async def handle_hook(request: web.Request) -> web.Response:
        received.append(await request.json())
        return web.json_response({"ok": True})

    async def handle_time(_request: web.Request) -> web.Response:
        return web.Response(status=200, headers={"Date": formatdate(usegmt=True)})

    app.router.add_post("/hook", handle_hook)
    app.router.add_head("/eams/stdElectCourse.action", handle_time)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    base_url = f"http://127.0.0.1:{port}"

    try:
        ok, _msg = await send_webhook_notification(f"{base_url}/hook", "测试标题", "测试内容")
        assert ok is True
        assert len(received) == 1

        time_res = await fetch_server_time_offset(base_url, proxy_url=None, is_mock=False)
        assert time_res["ok"] is True
        assert time_res["server_time"] is not None
        assert abs(int(time_res["offset_ms"])) < 5000
    finally:
        await runner.cleanup()


async def test_selection_run_persisted_on_completion(tmp_path: Path) -> None:
    mock_eams_state.reset()
    mock_app = FastAPI()
    mock_app.include_router(mock_eams_router)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 5.0
    while not server.started and time.time() < deadline:
        await asyncio.sleep(0.05)

    try:
        mock_url = f"http://127.0.0.1:{port}/api/mock/eams"
        db_engine = init_db(db_path=tmp_path / "runs.db")
        profile = EndpointProfile(
            key="mock_run_test",
            name="Mock",
            jw_base_url=mock_url,
            default_profile_id="202601",
            use_vpn=False,
            is_mock=True,
        )
        with Session(db_engine) as session:
            session.add(
                WishlistItem(
                    profile_key=profile.key,
                    election_profile_id="202601",
                    course_id="100105",
                    course_name="学术英语写作",
                    status="pending",
                )
            )
            session.commit()

        engine = CourseSelectorEngine(event_bus=EventBus(), eams_client=EamsClient())
        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies={"JSESSIONID": "RUN_TEST"},
            proxy_url=None,
            mode=SelectorMode.SNIPER,
            interval_ms=1000,
            jitter_ms=0,
        )
        wait_deadline = time.time() + 5.0
        while engine.is_running and time.time() < wait_deadline:
            await asyncio.sleep(0.1)

        assert engine.state == SelectorState.SUCCESS
        with Session(db_engine) as session:
            runs = session.exec(select(SelectionRun)).all()
            assert len(runs) == 1
            assert runs[0].state == "success"
            assert runs[0].succeeded_count == 1
            assert runs[0].attempts == 1
            assert runs[0].ended_at != ""
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
        mock_eams_state.reset()
