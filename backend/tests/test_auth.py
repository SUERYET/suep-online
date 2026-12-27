import pytest
from aiohttp import web

from app.core.auth import (
    AuthManager,
    build_cas_service_url,
    mask_cookie_value,
    parse_cookie_string,
)
from app.core.events import EventBus


def test_build_cas_service_url_uses_http_for_shiep_jw() -> None:
    assert (
        build_cas_service_url("https://jw.shiep.edu.cn")
        == "http://jw.shiep.edu.cn/eams/stdElectCourse.action"
    )
    assert (
        build_cas_service_url("https://jw.shiep.edu.cn/")
        == "http://jw.shiep.edu.cn/eams/stdElectCourse.action"
    )
    assert (
        build_cas_service_url("http://127.0.0.1:18000/api/mock/eams")
        == "http://127.0.0.1:18000/api/mock/eams/eams/stdElectCourse.action"
    )


def test_parse_cookie_string_and_mask() -> None:
    parsed = parse_cookie_string("Cookie: JSESSIONID=ABC1234567890XYZ; SERVERNAME=jw1; empty=")
    assert parsed == {"JSESSIONID": "ABC1234567890XYZ", "SERVERNAME": "jw1"}
    assert mask_cookie_value("ABC1234567890XYZ") == "ABC1...0XYZ"
    assert mask_cookie_value("jw1") == "***"

    with pytest.raises(ValueError):
        parse_cookie_string("invalid-cookie-string")


async def test_auth_verify_and_activate_profile_states() -> None:
    app = web.Application()

    async def handle_entry(request: web.Request) -> web.Response:
        token = request.cookies.get("JSESSIONID")
        if token == "valid-token":
            return web.Response(status=200, text="entry ok")
        if token == "fast-token":
            return web.Response(status=200, text="请不要过快点击")
        return web.Response(status=302, headers={"Location": "https://ids.shiep.edu.cn/login"})

    async def handle_default_page(request: web.Request) -> web.Response:
        pid = request.query.get("electionProfile.id")
        if pid == "1776":
            return web.Response(status=200, text="default ok")
        return web.Response(status=200, text="过快")

    app.router.add_get("/eams/stdElectCourse.action", handle_entry)
    app.router.add_get("/eams/stdElectCourse!defaultPage.action", handle_default_page)

    runner = web.AppRunner(app)
    await runner.setup()
    site = web.TCPSite(runner, "127.0.0.1", 0)
    await site.start()
    port = site._server.sockets[0].getsockname()[1]  # type: ignore[union-attr]
    base_url = f"http://127.0.0.1:{port}"

    auth = AuthManager(event_bus=EventBus())
    try:
        # 1. Valid cookie + successful profile activation
        auth.import_cookie("JSESSIONID=valid-token; SERVERNAME=jw2", username="20240001")
        v_ok = await auth.verify_session(base_url)
        assert v_ok["valid"] is True
        assert v_ok["code"] == "OK"

        a_ok = await auth.activate_eams_profile(base_url, "1776")
        assert a_ok["ok"] is True
        assert "1776" in auth.status()["activated_profiles"]

        # 2. Rate limited on defaultPage
        a_fast = await auth.activate_eams_profile(base_url, "9999")
        assert a_fast["ok"] is False
        assert a_fast["code"] == "RATE_LIMITED"

        # 3. Expired cookie -> 302
        auth.import_cookie("JSESSIONID=expired-token")
        v_exp = await auth.verify_session(base_url)
        assert v_exp["valid"] is False
        assert v_exp["code"] == "COOKIE_EXPIRED"

        # 4. Logout clears memory
        out = auth.logout()
        assert out["authenticated"] is False
        assert out["cookie_names"] == []
    finally:
        await runner.cleanup()
