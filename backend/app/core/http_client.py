import aiohttp
from aiohttp_socks import ProxyConnector

from app.core.db import EndpointProfile


def normalize_aiohttp_proxy_url(proxy_url: str) -> tuple[str, bool]:
    """Convert socks5h:// to socks5:// + rdns=True for python-socks compatibility."""
    if proxy_url.startswith("socks5h://"):
        return "socks5://" + proxy_url[len("socks5h://") :], True
    return proxy_url, True


def resolve_proxy_url(
    profile: EndpointProfile,
    vpn_connected: bool,
    vpn_socks_url: str | None,
) -> str | None:
    """Choose the isolated proxy URL for a given endpoint profile."""
    if profile.is_mock:
        return None
    if profile.use_vpn and vpn_connected and vpn_socks_url:
        return vpn_socks_url
    return None


def create_aiohttp_session(
    proxy_url: str | None = None,
    timeout_sec: float = 10.0,
) -> aiohttp.ClientSession:
    """Create an aiohttp session isolated from system/FlClash proxy env vars."""
    connector: aiohttp.BaseConnector
    if proxy_url:
        normalized_url, rdns = normalize_aiohttp_proxy_url(proxy_url)
        connector = ProxyConnector.from_url(normalized_url, rdns=rdns, ssl=False)
    else:
        connector = aiohttp.TCPConnector(ssl=False)

    timeout = aiohttp.ClientTimeout(total=timeout_sec)
    return aiohttp.ClientSession(
        connector=connector,
        timeout=timeout,
        trust_env=False,
    )
