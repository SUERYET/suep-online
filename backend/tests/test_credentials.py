from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from app.core.credentials import CredentialStore
from app.core.state import app_state
from app.main import app


def test_credential_store_dpapi_roundtrip_and_no_plaintext(tmp_path: Path) -> None:
    store = CredentialStore(tmp_path / "credentials.dpapi.json")
    assert store.is_supported() is True

    empty_meta = store.get_metadata()
    assert empty_meta == {
        "supported": True,
        "saved": False,
        "username": None,
        "updated_at": None,
    }
    assert store.load_secret() is None

    secret_pass = "S3cr3t!P@ss#中文$"
    saved_meta = store.save("20260001", secret_pass)
    assert saved_meta["saved"] is True
    assert saved_meta["username"] == "20260001"
    assert "password" not in saved_meta
    assert secret_pass not in str(saved_meta)

    raw_on_disk = store.file_path.read_text(encoding="utf-8")
    assert secret_pass not in raw_on_disk
    assert "password_dpapi_b64" in raw_on_disk

    loaded = store.load_secret()
    assert loaded == ("20260001", secret_pass)

    assert store.clear() is True
    assert store.clear() is False
    assert store.get_metadata()["saved"] is False
    assert store.load_secret() is None


def test_credential_api_and_vpn_start_fallback(tmp_path: Path, monkeypatch: Any) -> None:
    original_store = app_state.credential_store
    app_state.credential_store = CredentialStore(tmp_path / "api_creds.dpapi.json")
    captured: dict[str, Any] = {}

    async def fake_vpn_start(
        *,
        username: str,
        password: str,
        server: str | None = None,
        bind_port: int | None = None,
    ) -> dict[str, Any]:
        captured["username"] = username
        captured["password"] = password
        captured["server"] = server
        captured["bind_port"] = bind_port
        return {"state": "connected"}

    monkeypatch.setattr(app_state.vpn_manager, "start", fake_vpn_start)

    try:
        with TestClient(app) as client:
            r0 = client.get("/api/auth/credentials")
            assert r0.status_code == 200
            assert r0.json()["saved"] is False

            # Empty start without saved credentials fails cleanly
            r_missing = client.post("/api/vpn/start", json={})
            assert r_missing.status_code == 400

            # Save credentials
            r_save = client.post(
                "/api/auth/credentials",
                json={"username": "20260099", "password": "MyStrongPassword!"},
            )
            assert r_save.status_code == 200
            body = r_save.json()
            assert body["saved"] is True
            assert body["username"] == "20260099"
            assert "MyStrongPassword!" not in r_save.text

            # VPN start with empty username/password falls back to DPAPI store
            r_vpn = client.post("/api/vpn/start", json={"remember": True})
            assert r_vpn.status_code == 200
            assert r_vpn.json()["state"] == "connected"
            assert captured["username"] == "20260099"
            assert captured["password"] == "MyStrongPassword!"

            # Clear credentials
            r_del = client.delete("/api/auth/credentials")
            assert r_del.status_code == 200
            assert r_del.json()["saved"] is False
    finally:
        app_state.credential_store = original_store


def test_html_response_has_no_cache_header() -> None:
    with TestClient(app) as client:
        res = client.get("/")
        if res.status_code == 200 and "text/html" in res.headers.get("content-type", ""):
            assert res.headers.get("cache-control") == "no-cache"
