import asyncio
import time
from pathlib import Path

import pytest
from aiohttp import web

from app.core.db import (
    activate_profile,
    create_profile,
    delete_profile,
    get_active_profile,
    init_db,
    list_profiles,
    update_profile,
)
from app.core.events import EventBus
from app.core.http_client import create_aiohttp_session, normalize_aiohttp_proxy_url
from app.core.network import NetworkState, probe_endpoint, probe_network


def test_normalize_and_create_socks5h_session() -> None:
    normalized, rdns = normalize_aiohttp_proxy_url("socks5h://127.0.0.1:18080")
    assert normalized == "socks5://127.0.0.1:18080"
    assert rdns is True


async def test_create_aiohttp_session_accepts_socks5h() -> None:
    session = create_aiohttp_session(proxy_url="socks5h://127.0.0.1:18080", timeout_sec=2.0)
    try:
        assert session.trust_env is False
    finally:
        await session.close()


def test_db_profile_seeding_and_crud(tmp_path: Path) -> None:
    engine = init_db(db_path=tmp_path / "test.db")
    profiles = list_profiles(engine)
    assert len(profiles) == 3
    assert {p.key for p in profiles} == {"campus_default", "public_selection", "local_mock"}

    active = get_active_profile(engine)
    assert active.key == "campus_default"

    with pytest.raises(ValueError, match="内置通道不允许删除"):
        assert active.id is not None
        delete_profile(engine, active.id)

    custom = create_profile(
        engine,
        {
            "key": "backup_jw",
            "name": "备用入口",
            "jw_base_url": "https://jw2.shiep.edu.cn/",
            "ids_login_url": "",
            "default_profile_id": "1776",
            "use_vpn": False,
        },
    )
    assert custom.id is not None
    assert custom.jw_base_url == "https://jw2.shiep.edu.cn"

    updated = update_profile(engine, custom.id, {"name": "备用入口 v2", "default_profile_id": "1888"})
    assert updated.name == "备用入口 v2"
    assert updated.default_profile_id == "1888"

    activated = activate_profile(engine, custom.id)
    assert activated.is_active is True
    assert get_active_profile(engine).id == custom.id

    with pytest.raises(ValueError, match="不能删除当前激活中的通道"):
        delete_profile(engine, custom.id)

    # Switch back and delete custom profile
    campus = next(p for p in profiles if p.key == "campus_default")
    assert campus.id is not None
    activate_profile(engine, campus.id)
    delete_profile(engine, custom.id)
    assert len(list_profiles(engine)) == 3


async def test_probe_endpoint_enforces_hard_timeout() -> None:
    app = web.Application()

    async def handle_slow(_request: web.Request) -> web.Response:
        await asyncio.sleep(3.0)
        return web.Response(status=200, text="too late")

    app.router.add_get("/slow", handle_slow)
    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]

    try:
        async with create_aiohttp_session(proxy_url=None, timeout_sec=10.0) as session:
            started = time.perf_counter()
            res = await probe_endpoint(session, f"http://127.0.0.1:{port}/slow", timeout_sec=0.3)
            elapsed = time.perf_counter() - started

        assert res["ok"] is False
        assert res["error"] == "请求超时"
        assert elapsed < 1.5
    finally:
        await runner.cleanup()


async def test_probe_network_three_states(tmp_path: Path) -> None:
    app = web.Application()

    async def handle_jw(_request: web.Request) -> web.Response:
        return web.Response(status=200, text="ok")

    async def handle_ids(_request: web.Request) -> web.Response:
        return web.Response(status=200, text="ids ok")

    app.router.add_get("/eams/stdElectCourse.action", handle_jw)
    app.router.add_get("/authserver/login", handle_ids)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    base_url = f"http://127.0.0.1:{port}"

    engine = init_db(db_path=tmp_path / "net.db")
    bus = EventBus()

    try:
        # 1. Both JW and IDS reachable -> campus_ready
        p1 = create_profile(
            engine,
            {
                "key": "t1",
                "name": "Test Both",
                "jw_base_url": base_url,
                "ids_login_url": f"{base_url}/authserver/login",
                "use_vpn": False,
            },
        )
        res1 = await probe_network(p1, vpn_connected=False, vpn_socks_url=None, bus=bus)
        assert res1["state"] == NetworkState.CAMPUS_READY.value

        # 2. Only JW reachable (IDS returns 500) -> public_selection_only
        app_jw_only = web.Application()

        async def handle_jw_ok(_request: web.Request) -> web.Response:
            return web.Response(status=302, headers={"Location": "/login"})

        async def handle_ids_fail(_request: web.Request) -> web.Response:
            return web.Response(status=503, text="unavailable")

        app_jw_only.router.add_get("/eams/stdElectCourse.action", handle_jw_ok)
        app_jw_only.router.add_get("/authserver/login", handle_ids_fail)
        runner2 = web.AppRunner(app_jw_only)
        await runner2.setup()
        site2 = web.TCPSite(runner2, "127.0.0.1", 0)
        await site2.start()
        port2 = site2._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
        try:
            p2 = create_profile(
                engine,
                {
                    "key": "t2",
                    "name": "Test JW Only",
                    "jw_base_url": f"http://127.0.0.1:{port2}",
                    "ids_login_url": f"http://127.0.0.1:{port2}/authserver/login",
                    "use_vpn": False,
                },
            )
            res2 = await probe_network(p2, vpn_connected=False, vpn_socks_url=None, bus=bus)
            assert res2["state"] == NetworkState.PUBLIC_SELECTION_ONLY.value
        finally:
            await runner2.cleanup()

        # 3. Unreachable mock port -> offline
        p3 = create_profile(
            engine,
            {
                "key": "t3",
                "name": "Test Offline",
                "jw_base_url": "http://127.0.0.1:19999/mock",
                "ids_login_url": "",
                "use_vpn": False,
                "is_mock": True,
            },
        )
        res3 = await probe_network(
            p3, vpn_connected=False, vpn_socks_url=None, timeout_sec=0.5, bus=bus
        )
        assert res3["state"] == NetworkState.OFFLINE.value
    finally:
        await runner.cleanup()
