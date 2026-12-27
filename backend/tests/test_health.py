from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)


def test_health_check_returns_expected_payload() -> None:
    response = client.get("/api/health")
    assert response.status_code == 200

    data = response.json()
    assert data["status"] == "ok"
    assert data["app"] == "SUEP Online"
    assert data["version"] == "0.1.0"
    assert data["phase"] == "Phase 4"
    assert isinstance(data["serving_static_ui"], bool)
    assert data["host"] == "127.0.0.1"
    assert data["port"] == 18000
    assert isinstance(data["vpn_socks_port"], int)
    assert isinstance(data["vpn_binary_found"], bool)
    assert data["vpn_state"] in ("stopped", "starting", "connected", "stopping", "error")
    assert isinstance(data["timestamp"], str) and data["timestamp"]
