import asyncio
import ipaddress
import os
import re
import socket
import subprocess
import sys
from collections.abc import Mapping
from datetime import UTC, datetime
from enum import StrEnum
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlparse

from app.core.events import EventBus, EventLevel

ANSI_ESCAPE_RE = re.compile(r"\x1b\[[0-9;]*[A-Za-z]")
PROXY_ENV_KEYS = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")
FAKE_IP_NETWORK = ipaddress.ip_network("198.18.0.0/15")
PasswordMode = Literal["env", "cli_legacy", "unknown"]


class VpnState(StrEnum):
    STOPPED = "stopped"
    STARTING = "starting"
    CONNECTED = "connected"
    STOPPING = "stopping"
    ERROR = "error"


def strip_ansi(text: str) -> str:
    return ANSI_ESCAPE_RE.sub("", text)


def is_fake_ip_address(ip_str: str) -> bool:
    """Return True if ip_str falls inside Clash/Mihomo Fake-IP range (198.18.0.0/15)."""
    try:
        return ipaddress.ip_address(ip_str) in FAKE_IP_NETWORK
    except ValueError:
        return False


def detect_fake_ip_for_server(server: str) -> str | None:
    """Resolve VPN gateway hostname and return the Fake-IP string if hijacked by TUN."""
    raw = server.strip()
    if not raw:
        return None
    parsed = urlparse(raw if "://" in raw else f"https://{raw}")
    host = parsed.hostname
    if not host:
        return None
    try:
        infos = socket.getaddrinfo(host, parsed.port or 443, type=socket.SOCK_STREAM)
    except OSError:
        return None
    for info in infos:
        ip_str = str(info[4][0])
        if is_fake_ip_address(ip_str):
            return ip_str
    return None


def build_isolated_env(
    base_env: Mapping[str, str],
    password: str | None = None,
) -> dict[str, str]:
    """Strip FlClash/system proxy env vars and force NO_PROXY=* for the sidecar."""
    env = dict(base_env)
    for key in PROXY_ENV_KEYS:
        env.pop(key, None)
        env.pop(key.lower(), None)

    env["NO_PROXY"] = "*"
    env["no_proxy"] = "*"

    if password is not None:
        env["SHIEP_PIPELINE_PASSWORD"] = password

    return env


def detect_password_mode(binary_path: Path) -> PasswordMode:
    """Detect whether SHIEP-Pipeline supports SHIEP_PIPELINE_PASSWORD env var."""
    if not binary_path.is_file():
        return "unknown"

    creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    try:
        result = subprocess.run(
            [str(binary_path), "--help"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            env=build_isolated_env(os.environ),
            creationflags=creationflags,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return "unknown"

    combined = f"{result.stdout}\n{result.stderr}"
    if "SHIEP_PIPELINE_PASSWORD" in combined:
        return "env"
    if "--password" in combined:
        return "cli_legacy"
    return "unknown"


def find_available_port(
    preferred_port: int,
    host: str = "127.0.0.1",
    max_tries: int = 20,
) -> int:
    """Find a free loopback TCP port starting from preferred_port."""
    for offset in range(max_tries):
        candidate = preferred_port + offset
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            try:
                sock.bind((host, candidate))
                return candidate
            except OSError:
                continue
    raise RuntimeError(
        f"无法找到可用本地端口（已尝试 {host}:{preferred_port}..{preferred_port + max_tries - 1}）"
    )


def build_command_args(
    binary_path: Path,
    server: str,
    username: str,
    bind_addr: str,
    password: str | None,
    password_mode: PasswordMode,
    launcher: list[str] | None = None,
) -> list[str]:
    prefix = list(launcher) if launcher is not None else [str(binary_path)]
    args = [
        *prefix,
        "--server",
        server,
        "--username",
        username,
        "--bind",
        bind_addr,
    ]
    if password_mode == "cli_legacy":
        if not password:
            raise ValueError("当前 VPN 内核需要提供密码参数")
        args.extend(["--password", password])
    return args


def _classify_log_level(line: str) -> EventLevel:
    lower = line.lower()
    if any(token in lower for token in ("error", "failed", "fatal", "denied")):
        return "error"
    if any(token in lower for token in ("warn", "degraded", "unavailable")):
        return "warn"
    if any(token in lower for token in ("tunnel established", "listening on", "✓", "success")):
        return "success"
    return "info"


class VpnManager:
    """Manages SHIEP-Pipeline as an isolated local SOCKS5 sidecar subprocess.

    Uses subprocess.Popen + asyncio.to_thread so it works reliably on Windows
    even when `uvicorn --reload` runs on SelectorEventLoop.
    """

    def __init__(
        self,
        binary_path: Path,
        event_bus: EventBus,
        default_server: str = "https://vpn.shiep.edu.cn",
        default_port: int = 18080,
        launcher: list[str] | None = None,
        password_mode_override: PasswordMode | None = None,
    ) -> None:
        self.binary_path = binary_path
        self.event_bus = event_bus
        self.default_server = default_server
        self.default_port = default_port
        self._launcher = launcher

        self.bind_host = "127.0.0.1"
        self.bind_port = default_port
        self.server = default_server
        self.username: str | None = None
        self.state: VpnState = VpnState.STOPPED
        self.started_at: str | None = None
        self.connected_at: str | None = None
        self.last_error: str | None = None
        self.fake_ip_warning: str | None = None
        self._password_mode: PasswordMode | None = password_mode_override

        self._process: subprocess.Popen[bytes] | None = None
        self._reader_task: asyncio.Task[None] | None = None
        self._ready_event = asyncio.Event()
        self._exit_event = asyncio.Event()
        self._lock = asyncio.Lock()

    @property
    def is_connected(self) -> bool:
        return (
            self.state == VpnState.CONNECTED
            and self._process is not None
            and self._process.poll() is None
        )

    @property
    def socks_url(self) -> str | None:
        if not self.is_connected:
            return None
        return f"socks5h://{self.bind_host}:{self.bind_port}"

    @property
    def pid(self) -> int | None:
        if self._process is None or self._process.poll() is not None:
            return None
        return self._process.pid

    @property
    def password_mode(self) -> PasswordMode:
        if self._password_mode is None:
            self._password_mode = detect_password_mode(self.binary_path)
        return self._password_mode

    def status(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "binary_found": self.binary_path.is_file() or self._launcher is not None,
            "password_mode": self.password_mode,
            "isolation_active": True,
            "pid": self.pid,
            "username": self.username,
            "server": self.server,
            "bind_host": self.bind_host,
            "bind_port": self.bind_port,
            "socks_url": self.socks_url,
            "started_at": self.started_at,
            "connected_at": self.connected_at,
            "last_error": self.last_error,
            "fake_ip_warning": self.fake_ip_warning,
        }

    async def start(
        self,
        username: str,
        password: str,
        server: str | None = None,
        bind_port: int | None = None,
        ready_timeout: float = 15.0,
    ) -> dict[str, Any]:
        async with self._lock:
            clean_user = username.strip()
            clean_server = (server or self.default_server).strip()
            if not clean_user or not password:
                raise ValueError("学号和密码不能为空")
            if not clean_server:
                raise ValueError("VPN 服务器地址不能为空")
            if self._launcher is None and not self.binary_path.is_file():
                raise FileNotFoundError(
                    f"未找到 VPN 内核文件：{self.binary_path}，请参考 backend/bin/README.md 放置"
                )

            if self._process is not None and self._process.poll() is None:
                await self._stop_unlocked()

            preferred_port = bind_port or self.default_port
            chosen_port = find_available_port(preferred_port, host=self.bind_host)
            bind_addr = f"{self.bind_host}:{chosen_port}"

            mode = self.password_mode
            effective_mode: PasswordMode = "env" if mode == "unknown" else mode
            cmd_args = build_command_args(
                binary_path=self.binary_path,
                server=clean_server,
                username=clean_user,
                bind_addr=bind_addr,
                password=password,
                password_mode=effective_mode,
                launcher=self._launcher,
            )
            env = build_isolated_env(
                os.environ,
                password=password if effective_mode == "env" else None,
            )

            self._ready_event = asyncio.Event()
            self._exit_event = asyncio.Event()
            self.server = clean_server
            self.username = clean_user
            self.bind_port = chosen_port
            self.started_at = datetime.now(UTC).isoformat()
            self.connected_at = None
            self.last_error = None
            self.fake_ip_warning = None
            self.state = VpnState.STARTING

            fake_ip = await asyncio.to_thread(detect_fake_ip_for_server, clean_server)
            if fake_ip is not None:
                self.fake_ip_warning = (
                    f"检测到 {clean_server} 被解析为 Clash Fake-IP（{fake_ip}），"
                    "可能与 FlClash TUN 模式冲突。请在 dns.fake-ip-filter 添加 +.shiep.edu.cn "
                    "并添加 DIRECT 直连规则，或临时关闭 TUN。"
                )
                self.event_bus.publish("vpn", "warn", self.fake_ip_warning)

            mode_desc = (
                "环境变量传参" if effective_mode == "env" else "旧版内核兼容参数（建议升级）"
            )
            self.event_bus.publish(
                "vpn",
                "info",
                f"正在启动 SHIEP-Pipeline（监听 {bind_addr}，已隔离 FlClash 环境变量，{mode_desc}）",
            )

            creationflags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
            try:
                self._process = await asyncio.to_thread(
                    subprocess.Popen,
                    cmd_args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    bufsize=0,
                    env=env,
                    creationflags=creationflags,
                )
            except (OSError, ValueError, NotImplementedError) as exc:
                self._process = None
                self.state = VpnState.ERROR
                self.last_error = f"启动 VPN 进程失败：{exc}"
                self.event_bus.publish("vpn", "error", self.last_error)
                return self.status()

            self._reader_task = asyncio.create_task(
                self._read_output(self._process, secret=password)
            )

            ready_task = asyncio.create_task(self._ready_event.wait())
            exit_task = asyncio.create_task(self._exit_event.wait())
            try:
                done, pending = await asyncio.wait(
                    {ready_task, exit_task},
                    timeout=ready_timeout,
                    return_when=asyncio.FIRST_COMPLETED,
                )
                for task in pending:
                    task.cancel()

                if not done:
                    self.last_error = f"VPN 启动超时（{ready_timeout:.0f}s），请查看日志终端"
                    self.state = VpnState.ERROR
                    self.event_bus.publish("vpn", "error", self.last_error)
                    await self._stop_unlocked(keep_error=True)
                elif self.state == VpnState.CONNECTED:
                    # Give the SOCKS5 accept loop a brief moment to settle before auto-probe fires.
                    await asyncio.sleep(0.25)
            finally:
                for task in (ready_task, exit_task):
                    if not task.done():
                        task.cancel()

            return self.status()

    async def _read_output(self, proc: subprocess.Popen[bytes], secret: str) -> None:
        stdout = proc.stdout
        rc: int | None = None
        try:
            if stdout is not None:
                while True:
                    raw_line = await asyncio.to_thread(stdout.readline)
                    if not raw_line:
                        break
                    text = strip_ansi(raw_line.decode("utf-8", errors="replace")).strip()
                    if not text:
                        continue
                    if secret:
                        text = text.replace(secret, "***")

                    level = _classify_log_level(text)
                    self.event_bus.publish("vpn", level, text)

                    lower = text.lower()
                    if "listening on" in lower:
                        if self.state != VpnState.CONNECTED:
                            self.state = VpnState.CONNECTED
                            self.connected_at = datetime.now(UTC).isoformat()
                            self.event_bus.publish(
                                "vpn",
                                "success",
                                f"VPN 已就绪，本地隔离代理：{self.bind_host}:{self.bind_port}",
                            )
                        self._ready_event.set()
                    elif level == "error" and self.state in (VpnState.STARTING, VpnState.CONNECTED):
                        self.last_error = text

            rc = await asyncio.to_thread(proc.wait)
        finally:
            if stdout is not None:
                try:
                    stdout.close()
                except OSError:
                    pass
            if rc is None:
                rc = proc.poll()
            if self.state == VpnState.STOPPING:
                self.state = VpnState.STOPPED
            elif self.state in (VpnState.STARTING, VpnState.CONNECTED):
                self.state = VpnState.ERROR
                if not self.last_error:
                    self.last_error = f"VPN 进程意外退出（退出码 {rc}）"
                    self.event_bus.publish("vpn", "error", self.last_error)
            self._exit_event.set()

    async def stop(self) -> dict[str, Any]:
        async with self._lock:
            await self._stop_unlocked()
            return self.status()

    async def _stop_unlocked(self, keep_error: bool = False) -> None:
        proc = self._process
        reader = self._reader_task
        saved_error = self.last_error if keep_error else None

        if proc is not None and proc.poll() is None:
            self.state = VpnState.STOPPING
            self.event_bus.publish("vpn", "info", "正在停止 SHIEP-Pipeline 进程...")
            try:
                proc.terminate()
                await asyncio.wait_for(asyncio.to_thread(proc.wait), timeout=3.0)
            except TimeoutError:
                proc.kill()
                await asyncio.to_thread(proc.wait)
            except OSError:
                pass

        if reader is not None and not reader.done():
            try:
                await asyncio.wait_for(reader, timeout=2.0)
            except (TimeoutError, asyncio.CancelledError):
                reader.cancel()

        self._process = None
        self._reader_task = None
        self.connected_at = None
        self.started_at = None
        if keep_error and saved_error:
            self.state = VpnState.ERROR
            self.last_error = saved_error
        else:
            self.state = VpnState.STOPPED
            self.last_error = None
            self.event_bus.publish("vpn", "info", "VPN 已停止")
