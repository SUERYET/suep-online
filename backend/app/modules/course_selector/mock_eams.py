import copy
import re
from typing import Annotated, Any
from urllib.parse import parse_qs

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, PlainTextResponse, RedirectResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, delete

from app.core.state import app_state
from app.modules.course_selector.eams_client import detect_schedule_conflicts
from app.modules.course_selector.models import CourseCache, WishlistItem

MOCK_COURSES_SEED: dict[str, list[dict[str, Any]]] = {
    "202601": [
        {
            "id": 100101,
            "no": "CS201.01",
            "name": "人工智能导论",
            "credits": 2.0,
            "courseTypeName": "通识选修",
            "teachers": "张明",
            "stdCount": 58,
            "limitCount": 60,
            "arrangeInfo": [
                {"weekDay": 1, "startUnit": 3, "endUnit": 4, "weekState": "1-16周", "rooms": "教A201"}
            ],
        },
        {
            "id": 100102,
            "no": "EE305.01",
            "name": "电力系统自动化概论",
            "credits": 2.5,
            "courseTypeName": "专业选修",
            "teachers": "李华",
            "stdCount": 45,
            "limitCount": 45,
            "arrangeInfo": [
                {"weekDay": 2, "startUnit": 5, "endUnit": 6, "weekState": "1-16周", "rooms": "教B302"}
            ],
        },
        {
            "id": 100103,
            "no": "CS218.02",
            "name": "Python 数据分析实战",
            "credits": 2.0,
            "courseTypeName": "通识选修",
            "teachers": "王芳",
            "stdCount": 30,
            "limitCount": 50,
            "arrangeInfo": [
                {"weekDay": 1, "startUnit": 3, "endUnit": 4, "weekState": "1-16周", "rooms": "计机房104"}
            ],
        },
        {
            "id": 100104,
            "no": "EN212.01",
            "name": "碳中和与新能源技术",
            "credits": 1.5,
            "courseTypeName": "通识选修",
            "teachers": "陈伟",
            "stdCount": 40,
            "limitCount": 40,
            "arrangeInfo": [
                {"weekDay": 3, "startUnit": 1, "endUnit": 2, "weekState": "1-12周", "rooms": "教C105"}
            ],
        },
        {
            "id": 100105,
            "no": "FL108.03",
            "name": "学术英语写作",
            "credits": 2.0,
            "courseTypeName": "通识选修",
            "teachers": "赵敏",
            "stdCount": 18,
            "limitCount": 35,
            "arrangeInfo": [
                {"weekDay": 4, "startUnit": 7, "endUnit": 8, "weekState": "1-16周", "rooms": "教A408"}
            ],
        },
        {
            "id": 100106,
            "no": "LAW102.01",
            "name": "科技伦理与工程法规",
            "credits": 1.0,
            "courseTypeName": "通识选修",
            "teachers": "刘洋",
            "stdCount": 60,
            "limitCount": 60,
            "arrangeInfo": [
                {"weekDay": 5, "startUnit": 3, "endUnit": 4, "weekState": "1-8周", "rooms": "教D201"}
            ],
        },
        {
            "id": 100107,
            "no": "MG105.02",
            "name": "创新创业基础",
            "credits": 2.0,
            "courseTypeName": "通识选修",
            "teachers": "周磊",
            "stdCount": 25,
            "limitCount": 40,
            "arrangeInfo": [
                {"weekDay": 3, "startUnit": 5, "endUnit": 6, "weekState": "1-16周", "rooms": "教B109"}
            ],
        },
    ],
    "202602": [
        {
            "id": 200201,
            "no": "PE112.01",
            "name": "羽毛球提高班",
            "credits": 1.0,
            "courseTypeName": "体育专项",
            "teachers": "孙强",
            "stdCount": 30,
            "limitCount": 30,
            "arrangeInfo": [
                {"weekDay": 2, "startUnit": 7, "endUnit": 8, "weekState": "1-16周", "rooms": "体育馆1号场"}
            ],
        },
        {
            "id": 200202,
            "no": "PE108.02",
            "name": "乒乓球初级班",
            "credits": 1.0,
            "courseTypeName": "体育专项",
            "teachers": "吴涛",
            "stdCount": 22,
            "limitCount": 30,
            "arrangeInfo": [
                {"weekDay": 4, "startUnit": 3, "endUnit": 4, "weekState": "1-16周", "rooms": "乒乓球馆"}
            ],
        },
        {
            "id": 200203,
            "no": "PE120.01",
            "name": "游泳与救生",
            "credits": 1.0,
            "courseTypeName": "体育专项",
            "teachers": "郑洁",
            "stdCount": 19,
            "limitCount": 25,
            "arrangeInfo": [
                {"weekDay": 2, "startUnit": 7, "endUnit": 8, "weekState": "1-16周", "rooms": "游泳馆"}
            ],
        },
    ],
}


def _to_js_literal(value: Any) -> str:
    """Serialize Python data as non-standard JS object literals (unquoted keys, single quotes)."""
    if value is None:
        return "null"
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float)):
        return str(value)
    if isinstance(value, str):
        escaped = value.replace("\\", "\\\\").replace("'", "\\'")
        return f"'{escaped}'"
    if isinstance(value, list):
        return "[" + ",".join(_to_js_literal(item) for item in value) + "]"
    if isinstance(value, dict):
        pairs = []
        for k, v in value.items():
            key_str = str(k)
            if re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", key_str):
                pairs.append(f"{key_str}:{_to_js_literal(v)}")
            else:
                pairs.append(f"'{key_str}':{_to_js_literal(v)}")
        return "{" + ",".join(pairs) + "}"
    return f"'{value}'"


class MockEamsState:
    """In-memory local simulator of SHIEP tree-style EAMS course selection."""

    def __init__(self) -> None:
        self.courses_by_profile: dict[str, list[dict[str, Any]]] = {}
        self.selection_open = True
        self.force_cookie_expired = False
        self.force_rate_limit = False
        self.auto_release_after_attempts = 3
        self.activated_profiles: set[str] = set()
        self.selected_course_ids: set[str] = set()
        self.attempt_counts: dict[str, int] = {}
        self.reset()

    def reset(self) -> None:
        self.courses_by_profile = copy.deepcopy(MOCK_COURSES_SEED)
        self.selection_open = True
        self.force_cookie_expired = False
        self.force_rate_limit = False
        self.auto_release_after_attempts = 3
        self.activated_profiles.clear()
        self.selected_course_ids.clear()
        self.attempt_counts.clear()

    def find_course(self, course_id: str) -> tuple[str, dict[str, Any]] | tuple[None, None]:
        for pid, courses in self.courses_by_profile.items():
            for course in courses:
                if str(course["id"]) == str(course_id):
                    return pid, course
        return None, None

    def release_seat(self, course_id: str) -> dict[str, Any]:
        _, course = self.find_course(course_id)
        if course is None:
            raise LookupError(f"Mock 课程 {course_id} 不存在")
        if int(course["stdCount"]) > 0:
            course["stdCount"] = int(course["stdCount"]) - 1
        return {
            "course_id": str(course["id"]),
            "name": course["name"],
            "std_count": course["stdCount"],
            "limit_count": course["limitCount"],
        }

    def snapshot(self) -> dict[str, Any]:
        courses_summary = []
        for pid, courses in self.courses_by_profile.items():
            for c in courses:
                cid = str(c["id"])
                courses_summary.append(
                    {
                        "profile_id": pid,
                        "course_id": cid,
                        "name": c["name"],
                        "teacher": c["teachers"],
                        "std_count": c["stdCount"],
                        "limit_count": c["limitCount"],
                        "selected": cid in self.selected_course_ids,
                        "attempts": self.attempt_counts.get(cid, 0),
                    }
                )
        return {
            "selection_open": self.selection_open,
            "force_cookie_expired": self.force_cookie_expired,
            "force_rate_limit": self.force_rate_limit,
            "auto_release_after_attempts": self.auto_release_after_attempts,
            "profile_ids": list(self.courses_by_profile.keys()),
            "activated_profiles": sorted(self.activated_profiles),
            "selected_course_ids": sorted(self.selected_course_ids),
            "courses": courses_summary,
        }


mock_eams_state = MockEamsState()

mock_eams_router = APIRouter(prefix="/api/mock/eams", tags=["mock-eams"])
mock_control_router = APIRouter(prefix="/api/mock/control", tags=["mock-control"])


@mock_eams_router.get("")
@mock_eams_router.get("/")
async def mock_root() -> dict[str, str]:
    return {"status": "mock_eams_ready"}


def _cookie_missing_or_expired(request: Request) -> bool:
    if mock_eams_state.force_cookie_expired:
        return True
    return not request.cookies.get("JSESSIONID")


@mock_eams_router.get("/eams/stdElectCourse.action")
async def mock_entry(request: Request) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    if mock_eams_state.force_rate_limit:
        return PlainTextResponse("请不要过快点击", status_code=200)
    if not mock_eams_state.selection_open:
        return HTMLResponse(
            "<html><body><p>当前没有开放的选课轮次</p></body></html>",
            status_code=200,
        )
    html = """
    <html><body>
      <div class="elect-card">
        <h3>2026-2027学年通识与专业选修</h3>
        <p>选课时间：2026-12-24 09:00 ~ 2026-12-30 22:00</p>
        <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=202601">进入选课</a>
      </div>
      <div class="elect-card">
        <h3>2026-2027学年体育专项选课</h3>
        <p>选课时间：2026-12-25 10:00 ~ 2026-12-30 22:00</p>
        <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=202602">进入选课</a>
      </div>
    </body></html>
    """
    return HTMLResponse(html, status_code=200)


@mock_eams_router.get("/eams/stdElectCourse!defaultPage.action")
async def mock_default_page(
    request: Request,
    profile_id: Annotated[str, Query(alias="electionProfile.id")] = "",
) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    if mock_eams_state.force_rate_limit:
        return PlainTextResponse("请不要过快点击", status_code=200)
    if profile_id not in mock_eams_state.courses_by_profile:
        return PlainTextResponse(f"未知的 profileId: {profile_id}", status_code=404)
    mock_eams_state.activated_profiles.add(profile_id)
    return HTMLResponse(f"<html><body>Mock DefaultPage {profile_id} OK</body></html>")


@mock_eams_router.get("/eams/stdElectCourse!data.action")
async def mock_course_data(
    request: Request,
    profile_id: Annotated[str, Query(alias="profileId")] = "",
) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    if profile_id not in mock_eams_state.activated_profiles:
        return PlainTextResponse("错误：请先激活选课上下文 defaultPage", status_code=500)
    courses = mock_eams_state.courses_by_profile.get(profile_id, [])
    # Intentionally wrap a non-standard JS object literal array like real EAMS!
    js_body = f"var lessonJSONs = {_to_js_literal(courses)};"
    return PlainTextResponse(js_body, media_type="text/javascript; charset=utf-8")


@mock_eams_router.get("/eams/stdElectCourse!queryStdCount.action")
async def mock_query_std_count(request: Request) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    counts: dict[str, dict[str, int]] = {}
    for courses in mock_eams_state.courses_by_profile.values():
        for course in courses:
            counts[str(course["id"])] = {
                "sc": int(course["stdCount"]),
                "lc": int(course["limitCount"]),
            }
    js_body = f"window.lessonId2Counts = {_to_js_literal(counts)};"
    return PlainTextResponse(js_body, media_type="text/javascript; charset=utf-8")


@mock_eams_router.post("/eams/stdElectCourse!batchOperator.action")
async def mock_submit_course(
    request: Request,
    profile_id: Annotated[str, Query(alias="profileId")] = "",
) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    if mock_eams_state.force_rate_limit:
        return PlainTextResponse("请不要过快点击", status_code=200)
    if not mock_eams_state.selection_open:
        return PlainTextResponse("操作失败:当前选课不开放", status_code=200)
    if profile_id and profile_id not in mock_eams_state.activated_profiles:
        return PlainTextResponse("错误：非法参数，请先激活选课页面", status_code=200)

    raw_body = (await request.body()).decode("utf-8", errors="replace")
    parsed_form = parse_qs(raw_body)
    operator0 = (parsed_form.get("operator0") or [""])[0]
    course_id = operator0.split(":", 1)[0].strip()
    if not course_id:
        return PlainTextResponse("错误：缺少课程 ID", status_code=200)

    _, course = mock_eams_state.find_course(course_id)
    if course is None:
        return PlainTextResponse(f"错误：未找到课程 {course_id}", status_code=200)

    if course_id in mock_eams_state.selected_course_ids:
        return PlainTextResponse(f"提示：您已经选过《{course['name']}》", status_code=200)

    # Check schedule conflict against already selected courses in the mock.
    for existing_id in mock_eams_state.selected_course_ids:
        _, existing = mock_eams_state.find_course(existing_id)
        if existing is None:
            continue
        overlaps = detect_schedule_conflicts(
            course.get("arrangeInfo", []),
            existing.get("arrangeInfo", []),
        )
        if overlaps:
            return PlainTextResponse(
                f"选课失败：与已选课程《{existing['name']}》时间冲突（{'、'.join(overlaps)}）",
                status_code=200,
            )

    attempts = mock_eams_state.attempt_counts.get(course_id, 0) + 1
    mock_eams_state.attempt_counts[course_id] = attempts

    std_count = int(course["stdCount"])
    limit_count = int(course["limitCount"])
    if std_count >= limit_count:
        threshold = mock_eams_state.auto_release_after_attempts
        if threshold > 0 and attempts >= threshold:
            # Simulate a student dropping the course right after N attempts!
            course["stdCount"] = max(0, limit_count - 1)
            std_count = int(course["stdCount"])
        else:
            return PlainTextResponse(
                f"选课失败：《{course['name']}》人数已满（{std_count}/{limit_count}）",
                status_code=200,
            )

    course["stdCount"] = std_count + 1
    mock_eams_state.selected_course_ids.add(course_id)
    return PlainTextResponse(
        f"选课成功：《{course['name']}》（{course['stdCount']}/{limit_count}）",
        status_code=200,
    )


@mock_eams_router.get("/eams/teach/grade/course/person!search.action")
async def mock_grades(
    request: Request,
    semester_id: Annotated[str, Query(alias="semesterId")] = "",
) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    rows = [
        (
            "2025-2026 第2学期",
            "CS201",
            "CS201.01",
            "数据结构与算法",
            "专业必修",
            "4.0",
            "92",
            "92",
            "4.0",
            "404",
        ),
        (
            "2025-2026 第2学期",
            "EE104",
            "EE104.02",
            "电路原理(上)",
            "专业必修",
            "3.5",
            "48",
            "60",
            "1.0",
            "404",
        ),
        (
            "2025-2026 第2学期",
            "MA102",
            "MA102.01",
            "线性代数",
            "通识必修",
            "2.5",
            "54",
            "54",
            "0",
            "404",
        ),
        (
            "2026-2027 第1学期",
            "CS305",
            "CS305.01",
            "操作系统原理",
            "专业核心",
            "3.0",
            "88",
            "88",
            "3.7",
            "424",
        ),
        (
            "2026-2027 第1学期",
            "CS310",
            "CS310.01",
            "数据库原理",
            "专业核心",
            "4.0",
            "94",
            "94",
            "4.0",
            "424",
        ),
        (
            "2026-2027 第1学期",
            "FL201",
            "FL201.03",
            "大学英语(4)",
            "通识必修",
            "2.0",
            "79",
            "79",
            "2.9",
            "424",
        ),
    ]
    if semester_id:
        rows = [r for r in rows if r[9] == semester_id]
    trs = "\n".join(
        f"<tr><td>{r[0]}</td><td>{r[1]}</td><td>{r[2]}</td><td>{r[3]}</td>"
        f"<td>{r[4]}</td><td>{r[5]}</td><td>{r[6]}</td><td>{r[7]}</td><td>{r[8]}</td></tr>"
        for r in rows
    )
    html = f"""
    <html><body><table>
      <thead><tr><th>学年学期</th><th>课程代码</th><th>课程序号</th><th>课程名称</th><th>课程类别</th><th>学分</th><th>总评成绩</th><th>最终成绩</th><th>绩点</th></tr></thead>
      <tbody>{trs}</tbody>
    </table></body></html>
    """
    return HTMLResponse(html, status_code=200)


@mock_eams_router.get("/eams/myPlanCompl.action")
async def mock_study_plan(request: Request) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    html = """
    <html><body><table>
      <thead><tr><th>序号</th><th>课程代码</th><th>课程名称</th><th>学分</th><th>已获学分</th><th>成绩</th><th>是否完成</th></tr></thead>
      <tbody>
        <tr><td>（一）通识必修课程</td><td>42.0</td><td>38.0</td><td>缺4.0学分</td></tr>
        <tr><td>1</td><td>MA101</td><td>高等数学(上)</td><td>5.0</td><td>5.0</td><td>86</td><td>是</td></tr>
        <tr><td>2</td><td>MA102</td><td>线性代数</td><td>2.5</td><td>0.0</td><td>54</td><td>否</td></tr>
        <tr><td>（二）专业核心课程</td><td>56.0</td><td>44.0</td><td>缺12.0学分</td></tr>
        <tr><td>3</td><td>CS305</td><td>操作系统原理</td><td>3.0</td><td>0.0</td><td>在读</td><td>否</td></tr>
        <tr><td>4</td><td>CS401</td><td>编译原理</td><td>3.0</td><td>0.0</td><td>--</td><td>否</td></tr>
        <tr><td>5</td><td>CS402</td><td>计算机网络</td><td>3.5</td><td>0.0</td><td></td><td>否</td></tr>
        <tr><td>（三）通识选修课程</td><td>10.0</td><td>10.0</td><td>已完成</td></tr>
        <tr><td>6</td><td>GE108</td><td>科技伦理与工程法规</td><td>2.0</td><td>2.0</td><td>88</td><td>是</td></tr>
      </tbody>
    </table></body></html>
    """
    return HTMLResponse(html, status_code=200)


@mock_eams_router.get("/eams/stdExamTable!examTable.action")
async def mock_exams(request: Request) -> Any:
    if _cookie_missing_or_expired(request):
        return RedirectResponse(url="/mock-login-required", status_code=302)
    html = """
    <html><body><table>
      <thead><tr><th>课程序号</th><th>课程名称</th><th>考试类型</th><th>考试日期</th><th>考试时间</th><th>考试地点</th><th>座位号</th><th>状态</th></tr></thead>
      <tbody>
        <tr><td>CS305.01</td><td>操作系统原理</td><td>期末考试</td><td>2027-01-08</td><td>09:00-11:00</td><td>(临港)一教203</td><td>18</td><td>正常</td></tr>
        <tr><td>CS310.01</td><td>数据库原理</td><td>期末考试</td><td>2027-01-11</td><td>14:00-16:00</td><td>(临港)二教307</td><td>42</td><td>正常</td></tr>
        <tr><td>MA102.01</td><td>线性代数（补考）</td><td>补考</td><td>2027-02-22</td><td>09:00-11:00</td><td>(临港)一教105</td><td>7</td><td>正常</td></tr>
      </tbody>
    </table></body></html>
    """
    return HTMLResponse(html, status_code=200)


class MockConfigUpdate(BaseModel):
    selection_open: bool | None = None
    force_cookie_expired: bool | None = None
    force_rate_limit: bool | None = None
    auto_release_after_attempts: int | None = Field(default=None, ge=0, le=50)


@mock_control_router.get("/state")
async def get_mock_state() -> dict[str, Any]:
    return mock_eams_state.snapshot()


@mock_control_router.post("/config")
async def update_mock_config(payload: MockConfigUpdate) -> dict[str, Any]:
    if payload.selection_open is not None:
        mock_eams_state.selection_open = payload.selection_open
    if payload.force_cookie_expired is not None:
        mock_eams_state.force_cookie_expired = payload.force_cookie_expired
    if payload.force_rate_limit is not None:
        mock_eams_state.force_rate_limit = payload.force_rate_limit
    if payload.auto_release_after_attempts is not None:
        mock_eams_state.auto_release_after_attempts = payload.auto_release_after_attempts
    return mock_eams_state.snapshot()


@mock_control_router.post("/release-seat/{course_id}")
async def release_mock_seat(course_id: str) -> dict[str, Any]:
    try:
        released = mock_eams_state.release_seat(course_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    app_state.event_bus.publish(
        "selector",
        "info",
        f"[Mock] 已为《{released['name']}》模拟放出 1 个退课名额"
        f"（{released['std_count']}/{released['limit_count']}）",
    )
    return {"released": released, "state": mock_eams_state.snapshot()}


@mock_control_router.post("/reset")
async def reset_mock_state() -> dict[str, Any]:
    await app_state.selector_engine.reset()
    mock_eams_state.reset()
    db_engine = app_state.ensure_db()
    with Session(db_engine) as session:
        session.exec(delete(CourseCache).where(CourseCache.profile_key == "local_mock"))
        session.exec(delete(WishlistItem).where(WishlistItem.profile_key == "local_mock"))
        session.commit()
    app_state.event_bus.publish(
        "selector",
        "info",
        "[Mock] 已重置模拟教务、Mock 课程缓存、Mock 心愿单与引擎状态",
    )
    return mock_eams_state.snapshot()


@mock_control_router.post("/quick-login")
async def mock_quick_login() -> dict[str, Any]:
    """Import a valid local Mock Cookie and mark the session verified."""
    mock_eams_state.force_cookie_expired = False
    status = app_state.auth_manager.import_cookie(
        "JSESSIONID=MOCK_SESSION_2026; SERVERNAME=mock1",
        username="mock_student",
    )
    engine = app_state.ensure_db()
    from app.core.db import get_active_profile

    profile = get_active_profile(engine)
    if profile.is_mock:
        verify = await app_state.auth_manager.verify_session(profile.jw_base_url, proxy_url=None)
        status = app_state.auth_manager.status()
        return {"ok": bool(verify.get("valid")), "status": status, "verify": verify}
    return {"ok": True, "status": status}
