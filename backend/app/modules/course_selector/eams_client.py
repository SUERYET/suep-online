import asyncio
import json
import re
import time
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from enum import StrEnum
from typing import Any, Literal
from urllib.parse import parse_qs

import aiohttp

from app.core.auth import DEFAULT_EAMS_HEADERS
from app.core.http_client import create_aiohttp_session

WEEKDAY_NAMES: dict[int, str] = {
    1: "周一",
    2: "周二",
    3: "周三",
    4: "周四",
    5: "周五",
    6: "周六",
    7: "周日",
}

FULL_KEYWORDS: tuple[str, ...] = ("上限", "已满", "已达", "已经达到")
ERROR_KEYWORDS: tuple[str, ...] = ("失败", "错误", "fail", "error")


class SelectionOutcome(StrEnum):
    SUCCESS = "success"
    ALREADY_SELECTED = "already_selected"
    FAILED = "failed"
    CONFLICT = "conflict"
    RATE_LIMITED = "rate_limited"
    NOT_OPEN = "not_open"
    COOKIE_EXPIRED = "cookie_expired"
    ERROR = "error"


def fix_nonstandard_json(data_str: str) -> str:
    """Normalize JS object literals returned by legacy EAMS endpoints into valid JSON."""
    out: list[str] = []
    i = 0
    n = len(data_str)
    stack: list[str] = []
    expect_key = False

    while i < n:
        c = data_str[i]

        if c in ('"', "'"):
            quote = c
            out.append('"')
            i += 1
            while i < n:
                ch = data_str[i]
                if ch == "\\" and i + 1 < n:
                    out.append(ch)
                    out.append(data_str[i + 1])
                    i += 2
                    continue
                if ch == quote:
                    i += 1
                    break
                if ch == '"':
                    out.append('\\"')
                    i += 1
                    continue
                out.append(ch)
                i += 1
            out.append('"')
            expect_key = False
            continue

        if c == "{":
            stack.append("{")
            out.append(c)
            expect_key = True
            i += 1
            continue
        if c == "[":
            stack.append("[")
            out.append(c)
            expect_key = False
            i += 1
            continue
        if c in ("}", "]"):
            if stack:
                stack.pop()
            out.append(c)
            expect_key = False
            i += 1
            continue
        if c == ",":
            out.append(c)
            expect_key = bool(stack) and stack[-1] == "{"
            i += 1
            continue
        if c == ":":
            out.append(c)
            expect_key = False
            i += 1
            continue
        if c.isspace():
            out.append(c)
            i += 1
            continue

        if expect_key and (c.isalpha() or c == "_"):
            j = i
            while j < n and (data_str[j].isalnum() or data_str[j] == "_"):
                j += 1
            out.append('"' + data_str[i:j] + '"')
            i = j
            expect_key = False
            continue

        out.append(c)
        i += 1

    return "".join(out)


def parse_eams_json(raw_text: str, expect: Literal["array", "object"]) -> Any:
    """Extract and parse a JSON (or JS-object-literal) array/object from EAMS HTML/JS."""
    pattern = r"\[.*\]" if expect == "array" else r"\{.*\}"
    match = re.search(pattern, raw_text.strip(), re.DOTALL)
    if not match:
        raise ValueError("响应中未找到有效的课程数据片段")

    snippet = match.group(0)
    try:
        return json.loads(snippet)
    except json.JSONDecodeError:
        fixed = fix_nonstandard_json(snippet)
        return json.loads(fixed)


_BINARY_WEEK_RE = re.compile(r"^[01]{10,}$")


def format_week_state(week_state: str) -> str:
    """Decode EAMS 1-indexed binary weekState bitmask into readable Chinese (e.g. '1-16周')."""
    raw = week_state.strip()
    if not raw or not _BINARY_WEEK_RE.match(raw):
        return raw

    weeks = [idx for idx, ch in enumerate(raw) if ch == "1" and idx > 0]
    if not weeks:
        return ""

    if len(weeks) >= 3 and all(weeks[i + 1] - weeks[i] == 2 for i in range(len(weeks) - 1)):
        if all(w % 2 == 1 for w in weeks):
            return f"{weeks[0]}-{weeks[-1]}单周"
        return f"{weeks[0]}-{weeks[-1]}双周"

    ranges: list[str] = []
    start = prev = weeks[0]
    for w in weeks[1:]:
        if w == prev + 1:
            prev = w
        else:
            ranges.append(f"{start}-{prev}" if prev > start else f"{start}")
            start = prev = w
    ranges.append(f"{start}-{prev}" if prev > start else f"{start}")
    return f"{','.join(ranges)}周"


def _weeks_overlap(ws_a: str, ws_b: str) -> bool:
    """Return True if two weekState values overlap (conservatively True when non-binary)."""
    a, b = ws_a.strip(), ws_b.strip()
    if not (_BINARY_WEEK_RE.match(a) and _BINARY_WEEK_RE.match(b)):
        return True
    limit = min(len(a), len(b))
    return any(a[i] == "1" and b[i] == "1" for i in range(1, limit))


def normalize_schedule(arrange_info: Any) -> tuple[list[dict[str, Any]], str]:
    """Normalize EAMS arrangeInfo list into structured slots and human-readable text."""
    if not isinstance(arrange_info, list) or not arrange_info:
        return [], "待定"

    slots: list[dict[str, Any]] = []
    parts: list[str] = []
    for raw in arrange_info:
        if not isinstance(raw, dict):
            continue
        try:
            weekday = int(raw.get("weekDay", 0))
            start_unit = int(raw.get("startUnit", 0))
            end_unit = int(raw.get("endUnit", start_unit))
        except (TypeError, ValueError):
            continue
        if weekday <= 0 or start_unit <= 0:
            continue

        week_state = str(raw.get("weekState") or "").strip()
        rooms = str(raw.get("rooms") or "").strip()
        slot = {
            "weekDay": weekday,
            "startUnit": start_unit,
            "endUnit": max(end_unit, start_unit),
            "weekState": week_state,
            "rooms": rooms,
        }
        slots.append(slot)

        day_label = WEEKDAY_NAMES.get(weekday, f"周{weekday}")
        unit_label = f"{start_unit}-{slot['endUnit']}节" if slot["endUnit"] > start_unit else f"第{start_unit}节"
        week_label = format_week_state(week_state)
        meta = " · ".join(item for item in (week_label, rooms) if item)
        parts.append(f"{day_label} {unit_label} ({meta})" if meta else f"{day_label} {unit_label}")

    return slots, " / ".join(parts) if parts else "待定"


def detect_schedule_conflicts(
    slots_a: list[dict[str, Any]],
    slots_b: list[dict[str, Any]],
) -> list[str]:
    """Return human-readable overlap descriptions between two course schedules."""
    conflicts: list[str] = []
    seen: set[tuple[int, int, int]] = set()
    for sa in slots_a:
        for sb in slots_b:
            day_a = int(sa.get("weekDay", 0))
            day_b = int(sb.get("weekDay", 0))
            if day_a <= 0 or day_a != day_b:
                continue
            if not _weeks_overlap(str(sa.get("weekState") or ""), str(sb.get("weekState") or "")):
                continue
            start_a, end_a = int(sa.get("startUnit", 0)), int(sa.get("endUnit", 0))
            start_b, end_b = int(sb.get("startUnit", 0)), int(sb.get("endUnit", 0))
            overlap_start = max(start_a, start_b)
            overlap_end = min(end_a, end_b)
            if overlap_start <= overlap_end:
                key = (day_a, overlap_start, overlap_end)
                if key in seen:
                    continue
                seen.add(key)
                day_label = WEEKDAY_NAMES.get(day_a, f"周{day_a}")
                span = (
                    f"{overlap_start}-{overlap_end}节"
                    if overlap_end > overlap_start
                    else f"第{overlap_start}节"
                )
                conflicts.append(f"{day_label} {span}")
    return conflicts


def _to_int_or_none(value: Any) -> int | None:
    if value is None or value == "":
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _to_float(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def normalize_course_entry(raw: dict[str, Any], election_profile_id: str) -> dict[str, Any]:
    slots, schedule_text = normalize_schedule(raw.get("arrangeInfo"))
    return {
        "election_profile_id": election_profile_id,
        "course_id": str(raw.get("id", "")),
        "course_no": str(raw.get("no", "")),
        "name": str(raw.get("name", "")),
        "credits": _to_float(raw.get("credits", 0)),
        "course_type": str(raw.get("courseTypeName") or raw.get("type") or ""),
        "teacher": str(raw.get("teachers") or raw.get("teacher") or ""),
        "std_count": _to_int_or_none(raw.get("stdCount", raw.get("sc"))),
        "limit_count": _to_int_or_none(raw.get("limitCount", raw.get("lc"))),
        "schedule_json": json.dumps(slots, ensure_ascii=False),
        "schedule_text": schedule_text,
    }


def classify_selection_response(status_code: int, body_text: str) -> tuple[SelectionOutcome, str]:
    """Classify EAMS batchOperator response into structured outcome and message."""
    stripped = re.sub(r"<script\b[^>]*>.*?</script>", " ", body_text, flags=re.IGNORECASE | re.DOTALL)
    clean_text = re.sub(r"<[^>]+>", " ", stripped).strip()
    clean_text = re.sub(r"\s*if\s*\(\s*window\.electCourseTable\s*\).*", "", clean_text, flags=re.DOTALL)
    clean_text = re.sub(r"\s+", " ", clean_text).strip()

    if status_code == 302:
        return SelectionOutcome.COOKIE_EXPIRED, "Cookie 已过期（HTTP 302）"
    if status_code == 503:
        return SelectionOutcome.RATE_LIMITED, "触发服务器限流（HTTP 503）"

    if status_code == 200:
        if "已经选过" in clean_text:
            return SelectionOutcome.ALREADY_SELECTED, clean_text or "已经选过该课程"
        if "过快" in clean_text:
            return SelectionOutcome.RATE_LIMITED, clean_text or "请不要过快点击"
        if any(tok in clean_text for tok in ("当前选课不开放", "不在选课时间内", "选课未开始")):
            return SelectionOutcome.NOT_OPEN, clean_text or "操作失败：当前选课不开放"
        if "冲突" in clean_text:
            return SelectionOutcome.CONFLICT, clean_text or "选课时间冲突"
        if any(word in clean_text for word in FULL_KEYWORDS):
            return SelectionOutcome.FAILED, clean_text or "课程人数已满或达到上限"
        if any(word in clean_text.lower() for word in ERROR_KEYWORDS):
            return SelectionOutcome.ERROR, clean_text or "选课提交失败"
        return SelectionOutcome.SUCCESS, clean_text or "选课成功"

    return SelectionOutcome.ERROR, f"HTTP {status_code}: {clean_text or '未知响应'}"


_PROFILE_ID_RE = re.compile(
    r"(?:stdElectCourse!(?:defaultPage|data)\.action[^\"'<>]*?(?:electionProfile\.id|profileId)=(\d+)"
    r"|electionProfile\.id=(\d+))",
    re.IGNORECASE,
)
_HEADING_RE = re.compile(
    r"<(?:h[1-4]|strong|legend|th|(?:div|td|span)[^>]*class=[\"'][^\"']*title[^\"']*[\"'])[^>]*>(.*?)</(?:h[1-4]|strong|legend|th|div|td|span)>",
    re.IGNORECASE | re.DOTALL,
)
_BLOCK_SPLIT_RE = re.compile(r"</?(?:div|p|tr|td|th|li|br|h[1-6]|table|tbody|fieldset)[^>]*>", re.IGNORECASE)
_TIME_RANGE_RE = re.compile(
    r"\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}\s*[~至\-]\s*\d{4}-\d{2}-\d{2}\s+\d{2}:\d{2}"
)
_GENERIC_NAMES = {
    "进入选课",
    "进入",
    "选课",
    "开始选课",
    "查看",
    "注意事项",
    "选课说明",
    "温馨提示",
    "操作说明",
    "重要提示",
    "选课须知",
    "提示",
    "公告",
    "规则说明",
    "选课规则",
    "选课限制",
    "选课时间",
    "选课范围",
    "开放时间",
    "退课时间",
    "退课限制",
    "选课方式",
    "选课对象",
}
_SKIP_SUBSTRINGS = (
    "注意事项",
    "温馨提示",
    "选课须知",
    "选课限制",
    "选课时间",
    "选课范围",
    "选课规则",
    "退课限制",
    "退课时间",
    "操作说明",
    "重要提示",
    "选课说明",
    "选课方式",
    "选课对象",
    "进入选课",
)
# Longest-first specificity order for SHIEP's 4 official election sections.
_SHIEP_SECTIONS: tuple[tuple[str, str], ...] = (
    ("线上通识选修课", "线上通识选修课"),
    ("通识选修课", "通识选修课"),
    ("交叉融合课", "交叉融合课"),
)
_PREFERRED_TITLE_TOKENS = ("体育", "专业选修", "重修", "辅修", "学年", "学期", "轮次", "补选", "退选")

_QUERY_COUNT_URL_RE = re.compile(
    r"queryStdCount\.action\?([^\"'\s<>]+)",
    re.IGNORECASE,
)
_PROJECT_ID_RE = re.compile(r"projectId[\"']?\s*[:=]\s*[\"']?(\d+)", re.IGNORECASE)
_SEMESTER_ID_RE = re.compile(r"semesterId[\"']?\s*[:=]\s*[\"']?(\d+)", re.IGNORECASE)


def _clean_html_text(snippet: str) -> str:
    text = re.sub(r"<[^>]+>", " ", snippet)
    text = re.sub(r"\s+", " ", text).strip()
    return text


def _detect_section_category(text: str) -> str:
    for needle, category in _SHIEP_SECTIONS:
        if needle in text:
            return category
    if "选课" in text and not any(skip in text for skip in _SKIP_SUBSTRINGS):
        return "专业/主选课"
    return ""


def _trim_title(text: str, max_len: int = 60) -> str:
    cleaned = text.strip()
    return cleaned if len(cleaned) <= max_len else cleaned[:max_len] + "…"


def extract_std_count_params(default_page_html: str, profile_id: str) -> dict[str, str]:
    """Extract queryStdCount.action query params (projectId/semesterId/profileId) from HTML."""
    match = _QUERY_COUNT_URL_RE.search(default_page_html)
    if match:
        raw_qs = match.group(1).replace("&amp;", "&")
        parsed = parse_qs(raw_qs)
        params = {k: v[0] for k, v in parsed.items() if v and v[0]}
        if params:
            return params

    params = {}
    proj = _PROJECT_ID_RE.search(default_page_html)
    sem = _SEMESTER_ID_RE.search(default_page_html)
    if proj:
        params["projectId"] = proj.group(1)
    if sem:
        params["semesterId"] = sem.group(1)
    if profile_id and params:
        params["profileId"] = profile_id
    return params


def parse_election_profiles_html(html: str) -> list[dict[str, str]]:
    """Extract open election round profileIds, names, categories, and time windows."""
    rounds: list[dict[str, str]] = []
    seen: set[str] = set()
    prev_end = 0

    for match in _PROFILE_ID_RE.finditer(html):
        pid = match.group(1) or match.group(2)
        if not pid or pid in seen:
            continue
        seen.add(pid)

        window_start = max(prev_end, match.start() - 3000)
        lookback = html[window_start : match.start()]
        prev_end = match.end()

        # Gather candidates from both structured heading tags and block-level text lines.
        raw_candidates: list[str] = []
        for raw_heading in reversed(_HEADING_RE.findall(lookback)):
            raw_candidates.append(_clean_html_text(raw_heading))
        for raw_line in reversed(_BLOCK_SPLIT_RE.split(lookback)):
            line = _clean_html_text(raw_line)
            if line:
                raw_candidates.append(line)

        candidates: list[str] = []
        seen_cands: set[str] = set()
        for cand in raw_candidates:
            if not cand or len(cand) > 80 or cand in seen_cands:
                continue
            if cand in _GENERIC_NAMES or any(skip in cand for skip in _SKIP_SUBSTRINGS):
                continue
            if _TIME_RANGE_RE.fullmatch(cand):
                continue
            seen_cands.add(cand)
            candidates.append(cand)

        name = ""
        category = ""

        # Priority 1: Longest-first match against SHIEP's 3 specific section names.
        for needle, cat in _SHIEP_SECTIONS:
            for cand in candidates:
                if needle in cand:
                    name = _trim_title(cand)
                    category = cat
                    break
            if name:
                break

        # Priority 2: Semester/round/category headings (incl. main "选课" section).
        if not name:
            for cand in candidates:
                if any(tok in cand for tok in _PREFERRED_TITLE_TOKENS):
                    name = _trim_title(cand)
                    category = _detect_section_category(cand)
                    break

        # Priority 3: Any remaining non-noise heading mentioning "选课" (e.g. "选课").
        if not name:
            for cand in candidates:
                if "选课" in cand:
                    name = _trim_title(cand)
                    category = "专业/主选课"
                    break

        # Priority 4: Closest remaining heading or standalone fallback.
        if not name and candidates:
            name = _trim_title(candidates[0])
            category = _detect_section_category(name)
        if not name:
            name = f"选课轮次 {pid}"

        time_matches = _TIME_RANGE_RE.findall(lookback)
        time_range = time_matches[-1].strip() if time_matches else ""

        rounds.append(
            {
                "profile_id": pid,
                "name": name,
                "category": category,
                "time_range": time_range,
            }
        )

    return rounds


class EamsClient:
    """Async client for SHIEP EAMS course selection endpoints."""

    def __init__(self) -> None:
        self._count_params_by_profile: dict[str, dict[str, str]] = {}

    async def discover_profiles(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        proxy_url: str | None = None,
        timeout_sec: float = 10.0,
    ) -> dict[str, Any]:
        """Fetch stdElectCourse.action and parse available election profileIds."""
        if not cookies:
            raise PermissionError("尚未登录或导入 Cookie")

        entry_url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse.action"
        async with (
            create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as session,
            session.get(
                entry_url,
                headers=DEFAULT_EAMS_HEADERS,
                cookies=cookies,
                allow_redirects=False,
            ) as resp,
        ):
            if resp.status == 302:
                raise PermissionError("发现选课轮次失败：Cookie 已过期（HTTP 302）")
            if resp.status == 503:
                raise RuntimeError("触发频率限制（HTTP 503），请稍后再试")
            if resp.status != 200:
                raise RuntimeError(f"获取选课入口失败（HTTP {resp.status}）")
            html = await resp.text(encoding="utf-8", errors="replace")

        if "过快" in html:
            raise RuntimeError("触发频率限制（过快），请稍后再试")

        rounds = parse_election_profiles_html(html)
        message = (
            f"发现 {len(rounds)} 个开放选课轮次"
            if rounds
            else "当前教务系统未开放选课轮次"
        )
        return {"ok": True, "rounds": rounds, "message": message}

    async def activate_profiles(
        self,
        session: aiohttp.ClientSession,
        jw_base_url: str,
        cookies: dict[str, str],
        profile_ids: list[str],
    ) -> tuple[bool, str, str]:
        """Activate EAMS stateful session sequence: entry -> defaultPage per profileId."""
        base = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse"
        entry_url = f"{base}.action"

        try:
            async with session.get(
                entry_url,
                headers=DEFAULT_EAMS_HEADERS,
                cookies=cookies,
                allow_redirects=False,
            ) as r1:
                if r1.status == 302:
                    return False, "COOKIE_EXPIRED", "入口激活失败：Cookie 已过期（HTTP 302）"
                if r1.status == 503:
                    return False, "RATE_LIMITED", "入口激活触发限流（HTTP 503）"
                if r1.status != 200:
                    return False, "HTTP_ERROR", f"入口激活失败（HTTP {r1.status}）"
                if "过快" in await r1.text():
                    return False, "RATE_LIMITED", "入口激活触发频率限制（过快）"

            unique_pids = list(dict.fromkeys(pid.strip() for pid in profile_ids if pid.strip()))
            for idx, pid in enumerate(unique_pids):
                default_url = f"{base}!defaultPage.action?electionProfile.id={pid}"
                async with session.get(
                    default_url,
                    headers=DEFAULT_EAMS_HEADERS,
                    cookies=cookies,
                    allow_redirects=False,
                ) as r2:
                    if r2.status == 302:
                        return False, "COOKIE_EXPIRED", f"轮次 {pid} 激活失败：Cookie 已过期（302）"
                    if r2.status == 503:
                        return False, "RATE_LIMITED", f"轮次 {pid} 激活触发限流（503）"
                    if r2.status != 200:
                        return False, "HTTP_ERROR", f"轮次 {pid} 激活失败（HTTP {r2.status}）"
                    r2_text = await r2.text(encoding="utf-8", errors="replace")
                    if "过快" in r2_text:
                        return False, "RATE_LIMITED", f"轮次 {pid} 激活触发频率限制（过快）"
                    extracted = extract_std_count_params(r2_text, pid)
                    if extracted:
                        self._count_params_by_profile[pid] = extracted
                if idx + 1 < len(unique_pids):
                    await asyncio.sleep(0.2)

            return True, "OK", "上下文激活成功"
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            return False, "NETWORK_ERROR", f"上下文激活网络异常：{exc}"

    async def fetch_courses(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        profile_id: str,
        proxy_url: str | None = None,
        timeout_sec: float = 10.0,
    ) -> list[dict[str, Any]]:
        pid = profile_id.strip()
        if not pid:
            raise ValueError("profileId 不能为空")
        if not cookies:
            raise PermissionError("尚未登录或导入 Cookie")

        data_url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse!data.action?profileId={pid}"
        async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as session:
            ok, code, msg = await self.activate_profiles(session, jw_base_url, cookies, [pid])
            if not ok:
                if code == "COOKIE_EXPIRED":
                    raise PermissionError(msg)
                raise RuntimeError(msg)

            async with session.get(
                data_url,
                headers=DEFAULT_EAMS_HEADERS,
                cookies=cookies,
                allow_redirects=False,
            ) as resp:
                if resp.status == 302:
                    raise PermissionError("拉取课程失败：Cookie 已过期（HTTP 302）")
                if resp.status != 200:
                    raise RuntimeError(f"拉取课程失败（HTTP {resp.status}）")
                raw_text = await resp.text(encoding="utf-8", errors="replace")

            parsed = parse_eams_json(raw_text, expect="array")
            if not isinstance(parsed, list):
                raise TypeError("解析课程数据失败：返回格式不是列表")

            courses = [
                normalize_course_entry(item, pid)
                for item in parsed
                if isinstance(item, dict) and item.get("id") is not None
            ]

            # Best-effort fetch of live enrollment counts (stdCount is often 0 in !data.action).
            needs_counts = any(c["std_count"] in (None, 0) for c in courses)
            count_params = self._count_params_by_profile.get(pid)
            if needs_counts or count_params:
                try:
                    counts_url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse!queryStdCount.action"
                    async with session.get(
                        counts_url,
                        headers=DEFAULT_EAMS_HEADERS,
                        cookies=cookies,
                        params=count_params or None,
                        allow_redirects=False,
                    ) as c_resp:
                        if c_resp.status == 200:
                            c_raw = await c_resp.text(encoding="utf-8", errors="replace")
                            c_parsed = parse_eams_json(c_raw, expect="object")
                            if isinstance(c_parsed, dict):
                                for course in courses:
                                    entry = c_parsed.get(course["course_id"])
                                    if isinstance(entry, dict):
                                        sc = _to_int_or_none(entry.get("sc"))
                                        lc = _to_int_or_none(entry.get("lc"))
                                        if sc is not None:
                                            course["std_count"] = sc
                                        if lc is not None:
                                            course["limit_count"] = lc
                except (TimeoutError, aiohttp.ClientError, OSError, ValueError, json.JSONDecodeError):
                    pass

            return courses

    async def fetch_enrollment_counts(
        self,
        jw_base_url: str,
        cookies: dict[str, str],
        proxy_url: str | None = None,
        params: dict[str, str] | None = None,
        timeout_sec: float = 10.0,
    ) -> dict[str, dict[str, int]]:
        if not cookies:
            raise PermissionError("尚未登录或导入 Cookie")

        effective_params = params
        if effective_params is None and self._count_params_by_profile:
            effective_params = next(reversed(self._count_params_by_profile.values()))

        url = f"{jw_base_url.rstrip('/')}/eams/stdElectCourse!queryStdCount.action"
        async with (
            create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as session,
            session.get(
                url,
                headers=DEFAULT_EAMS_HEADERS,
                cookies=cookies,
                params=effective_params or None,
                allow_redirects=False,
            ) as resp,
        ):
            if resp.status == 302:
                raise PermissionError("刷新余量失败：Cookie 已过期（HTTP 302）")
            if resp.status != 200:
                raise RuntimeError(f"刷新余量失败（HTTP {resp.status}）")
            raw_text = await resp.text(encoding="utf-8", errors="replace")

        parsed = parse_eams_json(raw_text, expect="object")
        result: dict[str, dict[str, int]] = {}
        if isinstance(parsed, dict):
            for cid, entry in parsed.items():
                if not isinstance(entry, dict):
                    continue
                sc = _to_int_or_none(entry.get("sc"))
                lc = _to_int_or_none(entry.get("lc"))
                if sc is not None and lc is not None:
                    result[str(cid)] = {"sc": sc, "lc": lc}
        return result

    async def submit_course(
        self,
        session: aiohttp.ClientSession,
        jw_base_url: str,
        cookies: dict[str, str],
        profile_id: str,
        course_id: str,
    ) -> tuple[SelectionOutcome, str]:
        base = jw_base_url.rstrip("/")
        url = f"{base}/eams/stdElectCourse!batchOperator.action"
        headers = {
            **DEFAULT_EAMS_HEADERS,
            "Origin": base,
            "Referer": f"{base}/eams/stdElectCourse!defaultPage.action",
        }
        payload = {
            "optype": "true",
            "operator0": f"{course_id}:true:0",
        }
        try:
            async with session.post(
                url,
                headers=headers,
                cookies=cookies,
                params={"profileId": profile_id},
                data=payload,
                allow_redirects=False,
            ) as resp:
                body = await resp.text(encoding="utf-8", errors="replace")
                return classify_selection_response(resp.status, body)
        except (TimeoutError, aiohttp.ClientError, OSError) as exc:
            return SelectionOutcome.ERROR, f"网络异常：{exc}"


async def fetch_server_time_offset(
    jw_base_url: str,
    proxy_url: str | None = None,
    is_mock: bool = False,
    timeout_sec: float = 4.0,
) -> dict[str, Any]:
    """Estimate offset (ms) between target server HTTP Date header and local UTC clock."""
    base = jw_base_url.rstrip("/")
    target_url = base if is_mock else f"{base}/eams/stdElectCourse.action"

    try:
        async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=timeout_sec) as session:
            t0 = time.perf_counter()
            utc_before = datetime.now(UTC)

            async def _fetch_date(method: str) -> str | None:
                async with session.request(method, target_url, allow_redirects=False) as resp:
                    return resp.headers.get("Date")

            date_header = await asyncio.wait_for(_fetch_date("HEAD"), timeout=timeout_sec)
            if not date_header:
                date_header = await asyncio.wait_for(_fetch_date("GET"), timeout=timeout_sec)

            rtt_ms = round((time.perf_counter() - t0) * 1000)
            utc_after = datetime.now(UTC)
            local_mid = utc_before + (utc_after - utc_before) / 2

            if not date_header:
                return {
                    "ok": False,
                    "local_time": local_mid.isoformat(),
                    "server_time": None,
                    "offset_ms": 0,
                    "rtt_ms": rtt_ms,
                    "source": target_url,
                    "error": "响应中缺少 HTTP Date 头",
                }

            server_dt = parsedate_to_datetime(date_header)
            if server_dt.tzinfo is None:
                server_dt = server_dt.replace(tzinfo=UTC)
            else:
                server_dt = server_dt.astimezone(UTC)

            offset_ms = round((server_dt - local_mid).total_seconds() * 1000)
            return {
                "ok": True,
                "local_time": local_mid.isoformat(),
                "server_time": server_dt.isoformat(),
                "offset_ms": offset_ms,
                "rtt_ms": rtt_ms,
                "source": target_url,
                "error": None,
            }
    except (TimeoutError, aiohttp.ClientError, OSError, ValueError, TypeError) as exc:
        return {
            "ok": False,
            "local_time": datetime.now(UTC).isoformat(),
            "server_time": None,
            "offset_ms": 0,
            "rtt_ms": None,
            "source": target_url,
            "error": str(exc) or exc.__class__.__name__,
        }
