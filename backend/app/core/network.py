import asyncio
import time
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

import aiohttp

from app.core.db import EndpointProfile
from app.core.events import EventBus
from app.core.http_client import create_aiohttp_session, resolve_proxy_url


class NetworkState(StrEnum):
    CAMPUS_READY = "campus_ready"
    PUBLIC_SELECTION_ONLY = "public_selection_only"
    OFFLINE = "offline"


async def probe_endpoint(
    session: aiohttp.ClientSession,
    url: str,
    timeout_sec: float = 4.0,
) -> dict[str, Any]:
    """Probe a single HTTP endpoint with a hard asyncio timeout and redirects disabled."""
    started = time.perf_counter()

    async def _do_get() -> dict[str, Any]:
        async with session.get(url, allow_redirects=False) as resp:
            latency_ms = round((time.perf_counter() - started) * 1000)
            # Any HTTP status < 500 proves the target server is reachable (200/302/403).
            reachable = resp.status < 500
            return {
                "url": url,
                "ok": reachable,
                "status_code": resp.status,
                "latency_ms": latency_ms,
                "error": None if reachable else f"HTTP {resp.status}",
            }

    try:
        return await asyncio.wait_for(_do_get(), timeout=timeout_sec)
    except (TimeoutError, aiohttp.ClientError, OSError) as exc:
        if isinstance(exc, TimeoutError):
            return {
                "url": url,
                "ok": False,
                "status_code": None,
                "latency_ms": None,
                "error": "请求超时",
            }
        return {
            "url": url,
            "ok": False,
            "status_code": None,
            "latency_ms": None,
            "error": str(exc) or exc.__class__.__name__,
        }


async def probe_network(
    profile: EndpointProfile,
    vpn_connected: bool,
    vpn_socks_url: str | None,
    timeout_sec: float = 2.5,
    bus: EventBus | None = None,
) -> dict[str, Any]:
    """Run three-state reachability probe using the active endpoint profile."""
    proxy_url = resolve_proxy_url(profile, vpn_connected, vpn_socks_url)
    effective_timeout = max(timeout_sec, 4.0) if proxy_url is not None else timeout_sec
    base = profile.jw_base_url.rstrip("/")
    jw_url = base if profile.is_mock else f"{base}/eams/stdElectCourse.action"
    ids_url = profile.ids_login_url.strip()

    async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=effective_timeout) as session:
        if proxy_url is not None:
            # Probe sequentially over VPN SOCKS5 to avoid concurrent TLS handshakes
            # right after the tunnel starts.
            jw_res = await probe_endpoint(session, jw_url, timeout_sec=effective_timeout)
            ids_res = (
                await probe_endpoint(session, ids_url, timeout_sec=effective_timeout)
                if ids_url
                else None
            )
        elif ids_url:
            jw_res, ids_res = await asyncio.gather(
                probe_endpoint(session, jw_url, timeout_sec=effective_timeout),
                probe_endpoint(session, ids_url, timeout_sec=effective_timeout),
            )
        else:
            jw_res = await probe_endpoint(session, jw_url, timeout_sec=effective_timeout)
            ids_res = None

    jw_ok = bool(jw_res["ok"])
    ids_ok = bool(ids_res["ok"]) if ids_res is not None else False

    if profile.is_mock:
        if jw_ok:
            state = NetworkState.CAMPUS_READY
            label = "本地 Mock 通道已就绪"
        else:
            state = NetworkState.OFFLINE
            label = "本地 Mock 服务尚未启动"
    elif jw_ok and (vpn_connected or ids_ok):
        state = NetworkState.CAMPUS_READY
        label = "校园网 / VPN 已就绪"
    elif jw_ok:
        state = NetworkState.PUBLIC_SELECTION_ONLY
        label = "公网选课通道可达（内网功能需先连 VPN）"
    else:
        state = NetworkState.OFFLINE
        label = "无法连接教务系统"

    result: dict[str, Any] = {
        "state": state.value,
        "label": label,
        "profile_key": profile.key,
        "profile_name": profile.name,
        "using_vpn_proxy": proxy_url is not None,
        "proxy_url": proxy_url,
        "jw": jw_res,
        "ids": ids_res,
        "checked_at": datetime.now(UTC).isoformat(),
    }

    if bus is not None:
        level = (
            "success"
            if state == NetworkState.CAMPUS_READY
            else "warn"
            if state == NetworkState.PUBLIC_SELECTION_ONLY
            else "error"
        )
        latency = jw_res.get("latency_ms")
        suffix = f"（教务耗时 {latency}ms）" if latency is not None else ""
        bus.publish("network", level, f"网络探测：{label}{suffix}")

    return result
