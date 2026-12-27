import asyncio
import sys
from collections.abc import Awaitable, Callable
from typing import Any
from urllib.parse import urlparse

import aiohttp

from app.core.auth import DEFAULT_EAMS_HEADERS
from app.core.http_client import create_aiohttp_session
from app.modules.academic.parser import (
    filter_grades_by_semester,
    parse_exams_html,
    parse_exams_tables,
    parse_grades_html,
    parse_grades_tables,
    parse_plan_html,
    parse_plan_rows,
    parse_semester,
    semester_hint,
)

_FIND_TABS_FN = """
    function _findTabs() {
        const jqueryUiTabs = Array.from(document.querySelectorAll('a.ui-tabs-anchor'));
        if (jqueryUiTabs.length) return jqueryUiTabs;

        const isTabLike = (el) => {
            const cls = (el.className || '') + '';
            const role = el.getAttribute('role') || '';
            const href = el.getAttribute('href') || '';
            if (!/tab/i.test(cls) && role !== 'tab' && !el.hasAttribute('data-tab')
                && !/tab/i.test(href) && !el.closest('[class*="tab"],[role="tablist"]')) {
                return false;
            }
            if (el.closest('table')) return false;
            const text = (el.innerText || '').trim();
            if (!text || text.length > 30) return false;
            if (el.offsetParent === null && el.tagName !== 'A') return false;
            return true;
        };
        return Array.from(document.querySelectorAll('li, span, div, a')).filter(isTabLike);
    }
"""

_TAB_COUNT_JS = f"""() => {{
    {_FIND_TABS_FN}
    return _findTabs().length;
}}"""

_TAB_CLICK_JS = f"""(i) => {{
    {_FIND_TABS_FN}
    const el = _findTabs()[i];
    if (!el) return false;
    el.click();
    return true;
}}"""

_TABLES_JS = """() => {
    const tables = [];
    for (const table of document.querySelectorAll('table')) {
        const rows = [];
        for (const tr of table.querySelectorAll('tr')) {
            const cells = Array.from(tr.children).filter(
                el => el.tagName === 'TH' || el.tagName === 'TD'
            );
            if (cells.length >= 4) {
                const values = cells.map(
                    el => (el.innerText || el.textContent || '').replace(/\\s+/g, ' ').trim()
                );
                if (values.some(c => c.length > 0)) rows.push(values);
            }
        }
        if (rows.length > 0) tables.push(rows);
    }
    return tables;
}"""

_PLAN_ROWS_JS = """() => {
    const cnNums = ["一","二","三","四","五","六","七","八","九","十",
                    "十一","十二","十三","十四","十五"];
    function isTypeA(t) {
        return /^[（(][一二三四五六七八九十百]+[）)]/.test(t)
            || cnNums.some(n => t.startsWith(n));
    }
    const rows = [];
    for (const table of document.querySelectorAll('table')) {
        for (const tr of table.querySelectorAll('tr')) {
            const tds = Array.from(tr.children).filter(el => el.tagName === 'TD');
            if (!tds.length) continue;
            const cells = tds.map(
                td => (td.innerText || td.textContent || '').replace(/\\s+/g, ' ').trim()
            );
            const first = cells[0] || '';
            const nonEmpty = cells.filter(c => c.length > 0);
            if (!nonEmpty.length) continue;
            if (nonEmpty.every(c => /^\\d{1,2}$/.test(c))) continue;
            if (isTypeA(first) || /^\\d/.test(first)
                || first.includes('学分') || first.toUpperCase().includes('GPA')) {
                rows.push(cells);
            }
        }
    }
    return rows;
}"""


def _is_local_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except ValueError:
        return False
    return host in ("127.0.0.1", "localhost", "::1")


def _normalize_playwright_proxy(proxy_url: str) -> str:
    if proxy_url.startswith("socks5h://"):
        return "socks5://" + proxy_url[len("socks5h://") :]
    return proxy_url


def _dedup_rows(rows: list[list[str]]) -> list[list[str]]:
    seen: set[tuple[str, ...]] = set()
    out: list[list[str]] = []
    for row in rows:
        key = tuple(row)
        if key in seen:
            continue
        seen.add(key)
        out.append(row)
    return out


def _dedup_tables(tables: list[list[list[str]]]) -> list[list[list[str]]]:
    seen: set[tuple[tuple[str, ...], ...]] = set()
    out: list[list[list[str]]] = []
    for table in tables:
        key = tuple(tuple(row) for row in table)
        if not key or key in seen:
            continue
        seen.add(key)
        out.append(table)
    return out


async def _run_in_proactor[T](coro_fn: Callable[[], Awaitable[T]]) -> T:
    if sys.platform == "win32":
        loop = asyncio.get_running_loop()
        if not isinstance(loop, asyncio.ProactorEventLoop):

            def _worker() -> T:
                proactor_loop = asyncio.ProactorEventLoop()
                asyncio.set_event_loop(proactor_loop)
                try:
                    return proactor_loop.run_until_complete(coro_fn())
                finally:
                    proactor_loop.close()
                    asyncio.set_event_loop(None)

            return await asyncio.to_thread(_worker)
    return await coro_fn()


async def _auto_scroll(page: Any) -> None:
    await page.evaluate(
        """async () => {
            await new Promise(resolve => {
                let total = 0;
                const distance = 300;
                const timer = setInterval(() => {
                    window.scrollBy(0, distance);
                    total += distance;
                    if (total >= document.body.scrollHeight) {
                        clearInterval(timer);
                        resolve();
                    }
                }, 120);
                setTimeout(() => { clearInterval(timer); resolve(); }, 4000);
            });
        }"""
    )


async def _wait_for_tables(
    page: Any,
    error_types: tuple[type[BaseException], ...],
    min_rows: int = 2,
) -> None:
    try:
        await page.wait_for_function(
            """(min) => {
                for (const t of document.querySelectorAll('table')) {
                    if (t.querySelectorAll('tr').length >= min) return true;
                }
                return false;
            }""",
            arg=min_rows,
            timeout=8000,
        )
    except error_types:
        return


async def _settle_network(page: Any, error_types: tuple[type[BaseException], ...]) -> None:
    try:
        await page.wait_for_load_state("networkidle", timeout=3000)
    except error_types:
        return


async def _trigger_default_selection(
    page: Any,
    error_types: tuple[type[BaseException], ...],
    semester_id: str = "",
) -> None:
    js = """(targetSemesterId) => {
        const selects = Array.from(document.querySelectorAll('select'));
        for (const sel of selects) {
            const opts = Array.from(sel.options).filter(o => o.value && o.value !== '');
            if (!opts.length) continue;
            const matched = targetSemesterId
                ? opts.find(o => o.value === targetSemesterId)
                : null;
            sel.value = matched ? matched.value : opts[opts.length - 1].value;
            sel.dispatchEvent(new Event('change', { bubbles: true }));
        }
        const btnTexts = ['查询', '确定', '显示', '提交', '搜索'];
        const candidates = Array.from(
            document.querySelectorAll('button, input[type="button"], input[type="submit"], a')
        );
        for (const el of candidates) {
            const text = (el.innerText || el.value || '').trim();
            if (btnTexts.some(t => text.includes(t))) {
                el.click();
                break;
            }
        }
        return selects.length;
    }"""
    try:
        await page.evaluate(js, semester_id)
    except error_types:
        return
    for frame in page.frames:
        if frame == page.main_frame:
            continue
        try:
            await frame.evaluate(js, semester_id)
        except error_types:
            continue


async def _extract_from_frames(
    page: Any,
    js_code: str,
    error_types: tuple[type[BaseException], ...],
) -> list[list[str]]:
    all_rows: list[list[str]] = []
    try:
        data = await page.evaluate(js_code)
        if data:
            all_rows.extend(data)
    except error_types:
        pass
    for frame in page.frames:
        if frame == page.main_frame:
            continue
        try:
            data = await frame.evaluate(js_code)
            if data:
                all_rows.extend(data)
        except error_types:
            continue
    return _dedup_rows(all_rows)


async def _extract_tables_from_frames(
    page: Any,
    error_types: tuple[type[BaseException], ...],
) -> list[list[list[str]]]:
    all_tables: list[list[list[str]]] = []
    try:
        data = await page.evaluate(_TABLES_JS)
        if data:
            all_tables.extend(data)
    except error_types:
        pass
    for frame in page.frames:
        if frame == page.main_frame:
            continue
        try:
            data = await frame.evaluate(_TABLES_JS)
            if data:
                all_tables.extend(data)
        except error_types:
            continue
    return _dedup_tables(all_tables)


async def _collect_across_tabs(
    page: Any,
    extract_js: str,
    error_types: tuple[type[BaseException], ...],
    max_tabs: int = 12,
) -> list[list[str]]:
    all_rows: list[list[str]] = []

    async def _extract_now() -> None:
        all_rows.extend(await _extract_from_frames(page, extract_js, error_types))

    await _extract_now()

    targets = [page, *[f for f in page.frames if f != page.main_frame]]
    for target in targets:
        try:
            count = int(await target.evaluate(_TAB_COUNT_JS))
        except error_types:
            continue
        for idx in range(min(count, max_tabs)):
            try:
                clicked = bool(await target.evaluate(_TAB_CLICK_JS, idx))
            except error_types:
                continue
            if not clicked:
                continue
            await _settle_network(page, error_types)
            await page.wait_for_timeout(600)
            await _extract_now()

    return _dedup_rows(all_rows)


async def _collect_tables_across_tabs(
    page: Any,
    error_types: tuple[type[BaseException], ...],
    max_tabs: int = 12,
) -> list[list[list[str]]]:
    all_tables: list[list[list[str]]] = []

    async def _extract_now() -> None:
        all_tables.extend(await _extract_tables_from_frames(page, error_types))

    await _extract_now()

    targets = [page, *[f for f in page.frames if f != page.main_frame]]
    for target in targets:
        try:
            count = int(await target.evaluate(_TAB_COUNT_JS))
        except error_types:
            continue
        for idx in range(min(count, max_tabs)):
            try:
                clicked = bool(await target.evaluate(_TAB_CLICK_JS, idx))
            except error_types:
                continue
            if not clicked:
                continue
            await _settle_network(page, error_types)
            await page.wait_for_timeout(600)
            await _extract_now()

    return _dedup_tables(all_tables)


class AcademicService:
    """Async client for EAMS grades, study plan completion, and exam schedules."""

    async def _fetch_html(
        self,
        url: str,
        cookies: dict[str, str],
        proxy_url: str | None = None,
        timeout_sec: float = 12.0,
    ) -> str:
        if not cookies:
            raise PermissionError("尚未登录或导入 Cookie，请先完成统一身份认证")

        try:
            async with (
                create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as session,
                session.get(
                    url,
                    headers=DEFAULT_EAMS_HEADERS,
                    cookies=cookies,
                    allow_redirects=False,
                ) as resp,
            ):
                if resp.status == 302:
                    raise PermissionError("教务会话已过期（HTTP 302），请重新登录")
                if resp.status == 503:
                    raise RuntimeError("触发教务频率限制（HTTP 503），请稍后再试")
                if resp.status != 200:
                    raise RuntimeError(f"教务系统返回异常 HTTP {resp.status}")
                html = await resp.text(encoding="utf-8", errors="replace")
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            raise RuntimeError(f"请求教务系统失败：{exc}") from exc

        if "过快" in html:
            raise RuntimeError("触发教务频率限制（过快），请稍后再试")
        return html

    async def _check_playwright_auth(
        self,
        page: Any,
        error_types: tuple[type[BaseException], ...],
    ) -> None:
        current_url = str(page.url or "")
        try:
            content = await page.content()
        except error_types:
            content = ""
        if (
            "ids.shiep.edu.cn" in current_url
            or "authserver" in current_url
            or "应用未注册" in content
            or 'id="username"' in content
        ):
            raise PermissionError("教务会话已过期或未生效，请返回「概览与连接」重新登录")
        if "过快" in content and "<table" not in content.lower():
            raise RuntimeError("触发教务频率限制（过快），请稍后再试")

    async def _with_playwright_page[T](
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        proxy_url: str | None,
        timeout_sec: int,
        runner: Callable[[Any, tuple[type[BaseException], ...]], Awaitable[T]],
    ) -> T:
        if not cookies:
            raise PermissionError("尚未登录或导入 Cookie，请先完成统一身份认证")

        try:
            from playwright.async_api import Error as PlaywrightError
            from playwright.async_api import TimeoutError as PlaywrightTimeoutError
            from playwright.async_api import async_playwright
        except ImportError as exc:
            raise RuntimeError("未安装 playwright 依赖，请在 backend 目录运行 uv sync") from exc

        pw_errors: tuple[type[BaseException], ...] = (PlaywrightError, PlaywrightTimeoutError)
        host = (urlparse(jw_base_url).hostname or "jw.shiep.edu.cn").strip()

        async def _execute() -> T:
            launch_args = ["--disable-blink-features=AutomationControlled"]
            if proxy_url is None:
                launch_args.append("--no-proxy-server")

            ctx_opts: dict[str, Any] = {
                "ignore_https_errors": True,
                "user_agent": DEFAULT_EAMS_HEADERS["User-Agent"],
            }
            if proxy_url is not None:
                ctx_opts["proxy"] = {"server": _normalize_playwright_proxy(proxy_url)}

            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True, args=launch_args)
                try:
                    ctx = await browser.new_context(**ctx_opts)
                    await ctx.add_cookies(
                        [
                            {"name": name, "value": value, "domain": host, "path": "/"}
                            for name, value in cookies.items()
                            if name and value
                        ]
                    )
                    page = await ctx.new_page()
                    page.set_default_timeout(timeout_sec * 1000)
                    try:
                        return await runner(page, pw_errors)
                    finally:
                        try:
                            await page.close()
                        except pw_errors:
                            pass
                finally:
                    await browser.close()

        try:
            return await _run_in_proactor(_execute)
        except (PermissionError, RuntimeError):
            raise
        except pw_errors as exc:
            raise RuntimeError(f"Playwright 抓取教务页面失败：{exc}") from exc

    async def _scrape_with_playwright(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        urls: list[str],
        extract_js: str,
        proxy_url: str | None = None,
        trigger_selection: bool = False,
        across_tabs: bool = False,
        semester_id: str = "",
        timeout_sec: int = 30,
    ) -> list[list[str]]:
        async def _runner(page: Any, pw_errors: tuple[type[BaseException], ...]) -> list[list[str]]:
            for target_url in urls:
                await page.goto(target_url, wait_until="domcontentloaded")
                await self._check_playwright_auth(page, pw_errors)
                if trigger_selection:
                    await _trigger_default_selection(page, pw_errors, semester_id=semester_id)
                await _wait_for_tables(page, pw_errors, min_rows=2)
                await _settle_network(page, pw_errors)
                await _auto_scroll(page)

                if across_tabs:
                    rows = await _collect_across_tabs(page, extract_js, pw_errors)
                else:
                    rows = await _extract_from_frames(page, extract_js, pw_errors)
                if rows:
                    return rows
            return []

        return await self._with_playwright_page(
            jw_base_url=jw_base_url,
            cookies=cookies,
            proxy_url=proxy_url,
            timeout_sec=timeout_sec,
            runner=_runner,
        )

    async def _scrape_tables_with_playwright(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        urls: list[str],
        proxy_url: str | None = None,
        trigger_selection: bool = False,
        across_tabs: bool = False,
        semester_id: str = "",
        timeout_sec: int = 30,
    ) -> list[list[list[str]]]:
        async def _runner(
            page: Any,
            pw_errors: tuple[type[BaseException], ...],
        ) -> list[list[list[str]]]:
            for target_url in urls:
                await page.goto(target_url, wait_until="domcontentloaded")
                await self._check_playwright_auth(page, pw_errors)
                if trigger_selection:
                    await _trigger_default_selection(page, pw_errors, semester_id=semester_id)
                await _wait_for_tables(page, pw_errors, min_rows=2)
                await _settle_network(page, pw_errors)
                await _auto_scroll(page)

                if across_tabs:
                    tables = await _collect_tables_across_tabs(page, pw_errors)
                else:
                    tables = await _extract_tables_from_frames(page, pw_errors)
                if tables:
                    return tables
            return []

        return await self._with_playwright_page(
            jw_base_url=jw_base_url,
            cookies=cookies,
            proxy_url=proxy_url,
            timeout_sec=timeout_sec,
            runner=_runner,
        )

    async def fetch_grades(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        semester: str = "",
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        sid = parse_semester(semester)
        base_root = jw_base_url.rstrip("/")
        search_base = f"{base_root}/eams/teach/grade/course/person!search.action"
        history_url = f"{base_root}/eams/teach/grade/course/person!historyCourseGrade.action?projectType=MAJOR"

        if _is_local_url(jw_base_url):
            primary_url = f"{search_base}?semesterId={sid}" if sid else f"{search_base}?all=1"
            html = await self._fetch_html(primary_url, cookies, proxy_url=proxy_url)
            parsed = parse_grades_html(html)
        elif not sid:
            # All semesters: historyCourseGrade reliably includes every past semester's grades.
            tables = await self._scrape_tables_with_playwright(
                jw_base_url=jw_base_url,
                cookies=cookies,
                urls=[history_url],
                proxy_url=proxy_url,
            )
            parsed = parse_grades_tables(tables)
            if parsed["summary"]["total_courses"] == 0:
                fallback_tables = await self._scrape_tables_with_playwright(
                    jw_base_url=jw_base_url,
                    cookies=cookies,
                    urls=[f"{search_base}?all=1"],
                    proxy_url=proxy_url,
                )
                parsed = parse_grades_tables(fallback_tables)
        else:
            tables = await self._scrape_tables_with_playwright(
                jw_base_url=jw_base_url,
                cookies=cookies,
                urls=[f"{search_base}?semesterId={sid}"],
                proxy_url=proxy_url,
                semester_id=sid,
            )
            parsed = parse_grades_tables(tables)
            if parsed["summary"]["total_courses"] == 0:
                fallback_tables = await self._scrape_tables_with_playwright(
                    jw_base_url=jw_base_url,
                    cookies=cookies,
                    urls=[history_url],
                    proxy_url=proxy_url,
                )
                parsed = filter_grades_by_semester(
                    parse_grades_tables(fallback_tables),
                    semester,
                )

        parsed["semester_id"] = sid
        parsed["semester_hint"] = semester_hint(sid) if sid else "全部学期"
        return parsed

    async def fetch_plan(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        url = f"{jw_base_url.rstrip('/')}/eams/myPlanCompl.action"
        if _is_local_url(jw_base_url):
            html = await self._fetch_html(url, cookies, proxy_url=proxy_url)
            return parse_plan_html(html)

        rows = await self._scrape_with_playwright(
            jw_base_url=jw_base_url,
            cookies=cookies,
            urls=[url],
            extract_js=_PLAN_ROWS_JS,
            proxy_url=proxy_url,
            trigger_selection=True,
            across_tabs=True,
        )
        return parse_plan_rows(rows)

    async def fetch_exams(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        semester: str = "",
        proxy_url: str | None = None,
    ) -> dict[str, Any]:
        sid = parse_semester(semester)
        base_root = jw_base_url.rstrip("/")

        if _is_local_url(jw_base_url):
            base = f"{base_root}/eams/stdExamTable!examTable.action"
            url = f"{base}?semester.id={sid}" if sid else base
            html = await self._fetch_html(url, cookies, proxy_url=proxy_url)
            parsed = parse_exams_html(html)
        else:
            # stdExamTable.action redirects to the active semester's table cleanly,
            # whereas !examTable.action without semester.id returns HTTP 500.
            url = (
                f"{base_root}/eams/stdExamTable!examTable.action?semester.id={sid}"
                if sid
                else f"{base_root}/eams/stdExamTable.action"
            )
            tables = await self._scrape_tables_with_playwright(
                jw_base_url=jw_base_url,
                cookies=cookies,
                urls=[url],
                proxy_url=proxy_url,
                trigger_selection=False,
                across_tabs=True,
                semester_id=sid,
            )
            parsed = parse_exams_tables(tables)

        parsed["semester_id"] = sid
        parsed["semester_hint"] = semester_hint(sid) if sid else "当前/默认学期"
        return parsed
