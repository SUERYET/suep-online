import asyncio
import sys
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import aiohttp

from app.core.events import EventBus
from app.core.http_client import create_aiohttp_session

DEFAULT_EAMS_HEADERS: dict[str, str] = {
    "Accept": "text/html, */*; q=0.01",
    "Accept-Language": "zh-CN,zh;q=0.9,en-US;q=0.8,en;q=0.7",
    "Connection": "keep-alive",
    "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
    "Cache-Control": "no-cache",
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0"
    ),
    "X-Requested-With": "XMLHttpRequest",
}


def parse_cookie_string(raw: str) -> dict[str, str]:
    """Parse a raw HTTP Cookie header string into a dict."""
    text = raw.strip()
    if text.lower().startswith("cookie:"):
        text = text[7:].strip()

    cookies: dict[str, str] = {}
    for segment in text.split(";"):
        part = segment.strip()
        if not part or "=" not in part:
            continue
        name, value = part.split("=", 1)
        clean_name = name.strip()
        clean_value = value.strip()
        if clean_name and clean_value:
            cookies[clean_name] = clean_value

    if not cookies:
        raise ValueError("未能解析出有效 Cookie，请检查格式是否为 JSESSIONID=xxx; SERVERNAME=yyy")

    return cookies


def mask_cookie_value(value: str) -> str:
    if len(value) <= 10:
        return "***"
    return f"{value[:4]}...{value[-4:]}"


def build_cas_service_url(jw_base_url: str) -> str:
    """Build the CAS service URL registered in SHIEP IDS.

    SHIEP IDS registers http://jw.shiep.edu.cn/... as the allowed CAS service;
    passing https://jw.shiep.edu.cn/... returns "应用未注册".
    """
    base = jw_base_url.rstrip("/")
    if base.startswith("https://jw.shiep.edu.cn"):
        base = "http://" + base[len("https://") :]
    return f"{base}/eams/stdElectCourse.action"


def _normalize_playwright_proxy(proxy_url: str) -> str:
    # Chromium accepts socks5:// rather than socks5h:// (it resolves DNS over socks5).
    if proxy_url.startswith("socks5h://"):
        return "socks5://" + proxy_url[len("socks5h://") :]
    return proxy_url


class AuthManager:
    """In-memory unified authentication and EAMS session manager."""

    def __init__(self, event_bus: EventBus) -> None:
        self.event_bus = event_bus
        self._cookies: dict[str, str] = {}
        self._username: str | None = None
        self._auth_method: str | None = None
        self._authenticated_at: str | None = None
        self._last_verified_at: str | None = None
        self._valid: bool = False
        self._activated_profiles: set[str] = set()

    def get_cookies(self) -> dict[str, str]:
        return dict(self._cookies)

    def status(self) -> dict[str, Any]:
        return {
            "authenticated": bool(self._cookies),
            "valid": self._valid,
            "username": self._username,
            "auth_method": self._auth_method,
            "cookie_names": list(self._cookies.keys()),
            "masked_cookies": {k: mask_cookie_value(v) for k, v in self._cookies.items()},
            "authenticated_at": self._authenticated_at,
            "last_verified_at": self._last_verified_at,
            "activated_profiles": sorted(self._activated_profiles),
        }

    def import_cookie(self, raw_cookie: str, username: str | None = None) -> dict[str, Any]:
        parsed = parse_cookie_string(raw_cookie)
        self._cookies = parsed
        self._username = username.strip() if username else self._username
        self._auth_method = "manual_cookie"
        self._authenticated_at = datetime.now(UTC).isoformat()
        self._last_verified_at = None
        self._valid = False
        self._activated_profiles.clear()

        names = ", ".join(parsed.keys())
        self.event_bus.publish(
            "auth",
            "info",
            f"已导入手动 Cookie（{names}），仅驻留内存，建议点击验证会话",
        )
        return self.status()

    async def verify_session(
        self,
        jw_base_url: str,
        proxy_url: str | None = None,
        timeout_sec: float = 5.0,
    ) -> dict[str, Any]:
        if not self._cookies:
            self._valid = False
            return {
                "valid": False,
                "code": "NO_COOKIE",
                "message": "尚未导入或登录获取 Cookie",
            }

        check_url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse.action"
        try:
            async with (
                create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as s,
                s.get(
                    check_url,
                    headers=DEFAULT_EAMS_HEADERS,
                    cookies=self._cookies,
                    allow_redirects=False,
                ) as resp,
            ):
                self._last_verified_at = datetime.now(UTC).isoformat()
                if resp.status == 200:
                    body = await resp.text()
                    if "authserver" in body.lower() and 'id="username"' in body.lower():
                        self._valid = False
                        msg = "会话已失效（返回统一身份认证登录页）"
                        self.event_bus.publish("auth", "warn", msg)
                        return {"valid": False, "code": "COOKIE_EXPIRED", "message": msg}
                    self._valid = True
                    msg = "教务会话 Cookie 有效"
                    self.event_bus.publish("auth", "success", msg)
                    return {"valid": True, "code": "OK", "message": msg}

                if resp.status == 302:
                    self._valid = False
                    location = resp.headers.get("Location", "")
                    msg = "Cookie 已过期（教务系统返回 302 跳转），请重新登录"
                    self.event_bus.publish("auth", "warn", msg)
                    return {
                        "valid": False,
                        "code": "COOKIE_EXPIRED",
                        "message": msg,
                        "redirect_location": location,
                    }

                self._valid = False
                msg = f"会话校验返回异常 HTTP {resp.status}"
                self.event_bus.publish("auth", "error", msg)
                return {"valid": False, "code": "HTTP_ERROR", "message": msg}
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            self._valid = False
            msg = f"会话校验网络异常：{exc}"
            self.event_bus.publish("auth", "error", msg)
            return {"valid": False, "code": "NETWORK_ERROR", "message": msg}

    async def activate_eams_profile(
        self,
        jw_base_url: str,
        profile_id: str,
        proxy_url: str | None = None,
        timeout_sec: float = 5.0,
    ) -> dict[str, Any]:
        """Execute mandatory EAMS two-step activation: entry -> defaultPage."""
        pid = profile_id.strip()
        if not pid:
            return {"ok": False, "code": "INVALID_PROFILE", "message": "profileId 不能为空"}
        if not self._cookies:
            return {"ok": False, "code": "NO_COOKIE", "message": "尚未登录或导入 Cookie"}

        base = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse"
        entry_url = f"{base}.action"
        default_url = f"{base}!defaultPage.action?electionProfile.id={pid}"

        try:
            async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as s:
                async with s.get(
                    entry_url,
                    headers=DEFAULT_EAMS_HEADERS,
                    cookies=self._cookies,
                    allow_redirects=False,
                ) as r1:
                    if r1.status == 302:
                        self._valid = False
                        msg = "入口激活失败：Cookie 已过期（HTTP 302）"
                        self.event_bus.publish("auth", "warn", msg)
                        return {"ok": False, "code": "COOKIE_EXPIRED", "message": msg}
                    if r1.status != 200:
                        msg = f"入口激活失败（HTTP {r1.status}）"
                        self.event_bus.publish("auth", "error", msg)
                        return {"ok": False, "code": "HTTP_ERROR", "message": msg}
                    if "过快" in await r1.text():
                        msg = "入口激活触发频率限制（过快），请稍后再试"
                        self.event_bus.publish("auth", "warn", msg)
                        return {"ok": False, "code": "RATE_LIMITED", "message": msg}

                async with s.get(
                    default_url,
                    headers=DEFAULT_EAMS_HEADERS,
                    cookies=self._cookies,
                    allow_redirects=False,
                ) as r2:
                    if r2.status == 302:
                        self._valid = False
                        msg = f"轮次 {pid} 激活失败：Cookie 已过期（HTTP 302）"
                        self.event_bus.publish("auth", "warn", msg)
                        return {"ok": False, "code": "COOKIE_EXPIRED", "message": msg}
                    if r2.status != 200:
                        msg = f"轮次 {pid} 激活失败（HTTP {r2.status}）"
                        self.event_bus.publish("auth", "error", msg)
                        return {"ok": False, "code": "HTTP_ERROR", "message": msg}
                    if "过快" in await r2.text():
                        msg = f"轮次 {pid} 激活触发频率限制（过快），请稍后再试"
                        self.event_bus.publish("auth", "warn", msg)
                        return {"ok": False, "code": "RATE_LIMITED", "message": msg}

                self._valid = True
                self._activated_profiles.add(pid)
                self._last_verified_at = datetime.now(UTC).isoformat()
                msg = f"选课上下文激活成功（profileId={pid}）"
                self.event_bus.publish("auth", "success", msg)
                return {
                    "ok": True,
                    "code": "OK",
                    "profile_id": pid,
                    "message": msg,
                }
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            msg = f"激活选课上下文网络异常：{exc}"
            self.event_bus.publish("auth", "error", msg)
            return {"ok": False, "code": "NETWORK_ERROR", "message": msg}

    async def login_with_playwright(
        self,
        username: str,
        password: str,
        ids_login_url: str,
        jw_base_url: str,
        proxy_url: str | None = None,
        headless: bool = True,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """Authenticate via IDS using Playwright Chromium isolated from system proxy.

        On Windows, `uvicorn --reload` runs on SelectorEventLoop which cannot spawn
        Playwright subprocesses; automatically dispatch into a dedicated ProactorEventLoop
        thread when needed.
        """
        if sys.platform == "win32":
            loop = asyncio.get_running_loop()
            if not isinstance(loop, asyncio.ProactorEventLoop):

                def _run_in_proactor() -> dict[str, Any]:
                    proactor_loop = asyncio.ProactorEventLoop()
                    asyncio.set_event_loop(proactor_loop)
                    try:
                        return proactor_loop.run_until_complete(
                            self._login_with_playwright_impl(
                                username=username,
                                password=password,
                                ids_login_url=ids_login_url,
                                jw_base_url=jw_base_url,
                                proxy_url=proxy_url,
                                headless=headless,
                                timeout_sec=timeout_sec,
                            )
                        )
                    finally:
                        proactor_loop.close()
                        asyncio.set_event_loop(None)

                return await asyncio.to_thread(_run_in_proactor)

        return await self._login_with_playwright_impl(
            username=username,
            password=password,
            ids_login_url=ids_login_url,
            jw_base_url=jw_base_url,
            proxy_url=proxy_url,
            headless=headless,
            timeout_sec=timeout_sec,
        )

    async def _login_with_playwright_impl(
        self,
        username: str,
        password: str,
        ids_login_url: str,
        jw_base_url: str,
        proxy_url: str | None = None,
        headless: bool = True,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        clean_user = username.strip()
        if not clean_user or not password:
            return {"ok": False, "code": "INVALID_INPUT", "message": "学号和密码不能为空"}
        if not ids_login_url:
            return {
                "ok": False,
                "code": "IDS_NOT_CONFIGURED",
                "message": "当前通道未配置统一身份认证地址，请切换到校园网/VPN 通道或手动导入 Cookie",
            }

        try:
            from playwright.async_api import Error as PlaywrightError
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError:
            return {
                "ok": False,
                "code": "PLAYWRIGHT_MISSING",
                "message": "未安装 playwright 依赖，请在 backend 目录运行 uv sync",
            }

        target_url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse.action"
        cas_service_url = build_cas_service_url(jw_base_url)
        login_dest = f"{ids_login_url}?service={quote(cas_service_url, safe='')}"

        launch_args = ["--disable-blink-features=AutomationControlled"]
        if proxy_url is None:
            launch_args.append("--no-proxy-server")

        ctx_opts: dict[str, Any] = {
            "ignore_https_errors": True,
            "user_agent": DEFAULT_EAMS_HEADERS["User-Agent"],
        }
        if proxy_url is not None:
            ctx_opts["proxy"] = {"server": _normalize_playwright_proxy(proxy_url)}

        mode_label = "无头浏览器" if headless else "可见窗口"
        proxy_label = f"代理 {proxy_url}" if proxy_url else "隔离直连（忽略系统代理）"
        self.event_bus.publish(
            "auth",
            "info",
            f"正在使用 Playwright {mode_label}登录统一身份认证（{proxy_label}）...",
        )

        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=headless, args=launch_args)
                try:
                    ctx = await browser.new_context(**ctx_opts)
                    page = await ctx.new_page()
                    page.set_default_timeout(timeout_sec * 1000)

                    # Step 1: Prefer visiting EAMS directly so it redirects to the exact
                    # CAS login URL registered by the school. Fall back to ids_login_url.
                    try:
                        await page.goto(target_url, wait_until="domcontentloaded", timeout=10000)
                    except (PlaywrightTimeoutError, PlaywrightError):
                        await page.goto(login_dest, wait_until="domcontentloaded")

                    on_auth_page = "ids.shiep.edu.cn" in page.url or "authserver" in page.url
                    page_text = ""
                    try:
                        page_text = await page.content()
                    except (PlaywrightTimeoutError, PlaywrightError):
                        page_text = ""

                    has_login_form = 'id="username"' in page_text
                    if "应用未注册" in page_text or (not on_auth_page and not has_login_form):
                        # If not already logged into EAMS with course page loaded, fall back.
                        already_in_eams = (
                            "stdElectCourse" in page.url
                            and not on_auth_page
                            and "登录" not in page_text[:2000]
                        )
                        if not already_in_eams or "应用未注册" in page_text:
                            await page.goto(login_dest, wait_until="domcontentloaded")
                            on_auth_page = "ids.shiep.edu.cn" in page.url or "authserver" in page.url
                            try:
                                page_text = await page.content()
                            except (PlaywrightTimeoutError, PlaywrightError):
                                page_text = ""

                    need_form = on_auth_page or 'id="username"' in page_text
                    if need_form:
                        if "应用未注册" in page_text:
                            msg = (
                                "统一身份认证返回「应用未注册」，当前通道的 service 地址未在学校 CAS 注册"
                            )
                            self.event_bus.publish("auth", "error", msg)
                            return {"ok": False, "code": "UNREGISTERED_SERVICE", "message": msg}

                        try:
                            await page.wait_for_selector("input#username", timeout=15000)
                        except (PlaywrightTimeoutError, PlaywrightError):
                            msg = "统一身份认证登录表单加载失败，请检查校园网/VPN 连接"
                            self.event_bus.publish("auth", "error", msg)
                            return {"ok": False, "code": "FORM_NOT_LOADED", "message": msg}

                        captcha_visible = await page.is_visible("#captchaResponse")
                        await page.fill("input#username", clean_user)
                        await page.fill("input#password", password)

                        if captcha_visible and headless:
                            msg = (
                                "检测到验证码，请切换为「可见窗口登录」手动完成验证，"
                                "或使用手动粘贴 Cookie 兜底。"
                            )
                            self.event_bus.publish("auth", "warn", msg)
                            return {"ok": False, "code": "CAPTCHA_REQUIRED", "message": msg}

                        if captcha_visible and not headless:
                            self.event_bus.publish(
                                "auth",
                                "warn",
                                "检测到验证码，请在弹出的浏览器窗口中完成验证码并点击登录（等待最多 90 秒）...",
                            )
                            try:
                                await page.wait_for_url("**/jw.shiep.edu.cn/**", timeout=90000)
                            except (PlaywrightTimeoutError, PlaywrightError):
                                msg = "等待手动完成验证码登录超时"
                                self.event_bus.publish("auth", "error", msg)
                                return {"ok": False, "code": "LOGIN_TIMEOUT", "message": msg}
                        else:
                            clicked = False
                            for selector in (
                                'button[type="submit"]',
                                'input[type="submit"]',
                                "#login_submit",
                                'button:has-text("登录")',
                                'a:has-text("登录")',
                            ):
                                loc = page.locator(selector).first
                                if await loc.count() > 0 and await loc.is_visible():
                                    await loc.click(timeout=3000)
                                    clicked = True
                                    break
                            if not clicked:
                                msg = "未找到统一身份认证登录按钮"
                                self.event_bus.publish("auth", "error", msg)
                                return {"ok": False, "code": "SUBMIT_NOT_FOUND", "message": msg}

                            try:
                                await page.wait_for_url("**/jw.shiep.edu.cn/**", timeout=15000)
                            except (PlaywrightTimeoutError, PlaywrightError):
                                try:
                                    await page.wait_for_load_state("load", timeout=5000)
                                except (PlaywrightTimeoutError, PlaywrightError) as wait_exc:
                                    self.event_bus.publish(
                                        "auth",
                                        "warn",
                                        f"等待页面加载超时：{wait_exc}",
                                    )

                    if "jw.shiep.edu.cn" not in page.url and jw_base_url.rstrip("/") not in page.url:
                        detail = ""
                        for err_sel in ("#msg", ".auth_error"):
                            try:
                                err_loc = page.locator(err_sel).first
                                if await err_loc.count() > 0 and await err_loc.is_visible():
                                    detail = (await err_loc.inner_text()).strip()
                                    if detail:
                                        break
                            except (PlaywrightTimeoutError, PlaywrightError):
                                continue
                        msg = (
                            f"统一身份认证未通过：{detail}"
                            if detail
                            else "登录未完成（仍停留在认证页），请核对学号密码或改用可见窗口排查"
                        )
                        self.event_bus.publish("auth", "error", msg)
                        return {"ok": False, "code": "LOGIN_FAILED", "message": msg}

                    if "stdElectCourse.action" not in page.url:
                        try:
                            await page.goto(target_url, wait_until="domcontentloaded")
                        except (PlaywrightTimeoutError, PlaywrightError) as nav_exc:
                            self.event_bus.publish(
                                "auth",
                                "warn",
                                f"跳转选课入口页提示：{nav_exc}",
                            )

                    raw_cookies = await ctx.cookies()
                    extracted = {
                        c["name"]: c["value"]
                        for c in raw_cookies
                        if c.get("name") in ("JSESSIONID", "SERVERNAME")
                        or "jw.shiep.edu.cn" in c.get("domain", "")
                    }
                    if not extracted:
                        msg = "已跳转教务系统，但未提取到有效 Cookie"
                        self.event_bus.publish("auth", "error", msg)
                        return {"ok": False, "code": "EMPTY_COOKIES", "message": msg}

                    self._cookies = extracted
                    self._username = clean_user
                    self._auth_method = "playwright"
                    now = datetime.now(UTC).isoformat()
                    self._authenticated_at = now
                    self._last_verified_at = now
                    self._valid = True
                    self._activated_profiles.clear()

                    self.event_bus.publish(
                        "auth",
                        "success",
                        f"Playwright 登录成功，已获取 {len(extracted)} 个会话 Cookie（仅内存保存）",
                    )
                    return {
                        "ok": True,
                        "code": "OK",
                        "message": "登录成功",
                        "status": self.status(),
                    }
                finally:
                    await browser.close()
        except (PlaywrightError, TimeoutError, OSError) as exc:
            err_text = str(exc)
            if "Executable doesn't exist" in err_text or "playwright install" in err_text:
                msg = (
                    "未找到 Playwright Chromium 内核，请在 backend 目录（PowerShell）运行："
                    '$env:PLAYWRIGHT_DOWNLOAD_HOST="https://npmmirror.com/mirrors/playwright"; '
                    "uv run playwright install chromium"
                )
                self.event_bus.publish("auth", "error", msg)
                return {"ok": False, "code": "BROWSER_NOT_INSTALLED", "message": msg}

            msg = f"Playwright 登录异常：{err_text}"
            self.event_bus.publish("auth", "error", msg)
            return {"ok": False, "code": "PLAYWRIGHT_ERROR", "message": msg}

    def logout(self) -> dict[str, Any]:
        self._cookies.clear()
        self._username = None
        self._auth_method = None
        self._authenticated_at = None
        self._last_verified_at = None
        self._valid = False
        self._activated_profiles.clear()
        self.event_bus.publish("auth", "info", "已退出登录并清空内存中的会话 Cookie")
        return self.status()
