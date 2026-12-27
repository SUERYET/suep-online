import asyncio
import sys
from pathlib import Path

from app.core.events import EventBus
from app.core.vpn import (
    VpnManager,
    VpnState,
    build_command_args,
    build_isolated_env,
    is_fake_ip_address,
    strip_ansi,
)


def test_is_fake_ip_address() -> None:
    assert is_fake_ip_address("198.18.0.6") is True
    assert is_fake_ip_address("198.19.255.254") is True
    assert is_fake_ip_address("210.35.90.35") is False
    assert is_fake_ip_address("127.0.0.1") is False
    assert is_fake_ip_address("not-an-ip") is False


def test_build_isolated_env_strips_proxy_vars_and_sets_no_proxy() -> None:
    base = {
        "PATH": "C:\\Windows",
        "HTTP_PROXY": "http://127.0.0.1:7890",
        "HTTPS_PROXY": "http://127.0.0.1:7890",
        "ALL_PROXY": "socks5://127.0.0.1:7890",
        "http_proxy": "http://127.0.0.1:7890",
        "https_proxy": "http://127.0.0.1:7890",
        "all_proxy": "socks5://127.0.0.1:7890",
    }
    env = build_isolated_env(base, password="secret-value")
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        assert key not in env
    assert env["NO_PROXY"] == "*"
    assert env["no_proxy"] == "*"
    assert env["SHIEP_PIPELINE_PASSWORD"] == "secret-value"
    assert env["PATH"] == "C:\\Windows"


def test_build_command_args_env_vs_legacy() -> None:
    binary = Path("C:/fake/SHIEP-Pipeline.exe")

    env_args = build_command_args(
        binary_path=binary,
        server="https://vpn.shiep.edu.cn",
        username="20240001",
        bind_addr="127.0.0.1:18080",
        password="secret",
        password_mode="env",
    )
    assert "--password" not in env_args
    assert "secret" not in env_args

    legacy_args = build_command_args(
        binary_path=binary,
        server="https://vpn.shiep.edu.cn",
        username="20240001",
        bind_addr="127.0.0.1:18080",
        password="secret",
        password_mode="cli_legacy",
    )
    assert "--password" in legacy_args
    assert "secret" in legacy_args


def test_strip_ansi_removes_color_sequences() -> None:
    raw = "\x1b[32m[VPN]\x1b[0m ✓ tunnel established on \x1b[1;36m127.0.0.1:18080\x1b[0m"
    assert strip_ansi(raw) == "[VPN] ✓ tunnel established on 127.0.0.1:18080"


async def test_vpn_manager_lifecycle_with_fake_sidecar(tmp_path: Path) -> None:
    fake_script = tmp_path / "fake_pipeline.py"
    fake_script.write_text(
        """
import os
import sys
import time

pw = os.environ.get("SHIEP_PIPELINE_PASSWORD", "")
print("\\x1b[36m[APP]\\x1b[0m starting with secret=" + pw, flush=True)
print("\\x1b[32m[VPN]\\x1b[0m tunnel established", flush=True)
print("[APP] listening on 127.0.0.1:18080", flush=True)
print("NO_PROXY=" + os.environ.get("NO_PROXY", ""), flush=True)
print("HTTP_PROXY=" + os.environ.get("HTTP_PROXY", "NONE"), flush=True)
time.sleep(30)
""".strip(),
        encoding="utf-8",
    )

    bus = EventBus()
    manager = VpnManager(
        binary_path=fake_script,
        event_bus=bus,
        default_server="https://vpn.shiep.edu.cn",
        default_port=18900,
        launcher=[sys.executable, str(fake_script)],
        password_mode_override="env",
    )

    assert manager.state == VpnState.STOPPED
    status = await manager.start(
        username="20240001",
        password="super-secret-password",
        ready_timeout=5.0,
    )
    assert status["state"] == "connected"
    assert status["pid"] is not None
    assert status["socks_url"] == f"socks5h://127.0.0.1:{status['bind_port']}"

    # Verify ANSI stripped and password redacted in SSE history
    messages = [e.message for e in bus.recent(limit=50, channel="vpn")]
    assert any("tunnel established" in m for m in messages)
    assert all("super-secret-password" not in m for m in messages)
    assert all("\x1b[" not in m for m in messages)

    stopped = await manager.stop()
    assert stopped["state"] == "stopped"
    assert stopped["pid"] is None
    assert manager.socks_url is None


def test_vpn_manager_works_on_selector_event_loop(tmp_path: Path) -> None:
    """Regression test: Windows uvicorn --reload uses SelectorEventLoop."""
    fake_script = tmp_path / "fake_selector_pipeline.py"
    fake_script.write_text(
        """
import time
print("[VPN] tunnel established", flush=True)
print("[APP] listening on 127.0.0.1:18910", flush=True)
time.sleep(30)
""".strip(),
        encoding="utf-8",
    )

    async def _run() -> None:
        bus = EventBus()
        manager = VpnManager(
            binary_path=fake_script,
            event_bus=bus,
            default_server="https://vpn.shiep.edu.cn",
            default_port=18910,
            launcher=[sys.executable, str(fake_script)],
            password_mode_override="env",
        )
        started = await manager.start(username="u1", password="pw1", ready_timeout=5.0)
        assert started["state"] == "connected"
        assert started["pid"] is not None
        stopped = await manager.stop()
        assert stopped["state"] == "stopped"

    loop = asyncio.SelectorEventLoop()
    try:
        loop.run_until_complete(_run())
    finally:
        loop.close()


async def test_vpn_manager_handles_immediate_exit_as_error(tmp_path: Path) -> None:
    fail_script = tmp_path / "fake_fail.py"
    fail_script.write_text(
        """
import sys
print("[CLI] ERROR: login_auth request failed", file=sys.stderr, flush=True)
sys.exit(1)
""".strip(),
        encoding="utf-8",
    )

    bus = EventBus()
    manager = VpnManager(
        binary_path=fail_script,
        event_bus=bus,
        default_server="https://127.0.0.1:1",
        default_port=18920,
        launcher=[sys.executable, str(fail_script)],
        password_mode_override="env",
    )
    status = await manager.start(username="u1", password="pw1", ready_timeout=5.0)
    assert status["state"] == "error"
    assert status["pid"] is None
    assert status["last_error"] is not None
    assert "login_auth request failed" in status["last_error"]
