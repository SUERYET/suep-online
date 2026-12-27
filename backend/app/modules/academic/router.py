from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from app.core.db import get_active_profile
from app.core.http_client import resolve_proxy_url
from app.core.state import app_state
from app.modules.academic.parser import build_exams_ics
from app.modules.academic.service import AcademicService

router = APIRouter(prefix="/api/academic", tags=["academic"])
academic_service = AcademicService()


def _resolve_context() -> tuple[str, dict[str, str], str | None]:
    engine = app_state.ensure_db()
    profile = get_active_profile(engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()
    return profile.jw_base_url, cookies, proxy_url


@router.get("/grades")
async def get_grades(
    semester: Annotated[str, Query(description="支持 '26-1'、'2026-1' 或学期 ID，留空查全部")] = "",
) -> dict[str, Any]:
    jw_base_url, cookies, proxy_url = _resolve_context()
    try:
        result = await academic_service.fetch_grades(
            jw_base_url=jw_base_url,
            cookies=cookies,
            semester=semester,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    gpa_val = result["summary"]["weighted_gpa"]
    gpa_text = str(gpa_val) if gpa_val is not None else "-"
    app_state.event_bus.publish(
        "system",
        "success",
        f"已拉取成绩 {result['summary']['total_courses']} 门（加权 GPA：{gpa_text}）",
    )
    return result


@router.get("/plan")
async def get_study_plan() -> dict[str, Any]:
    jw_base_url, cookies, proxy_url = _resolve_context()
    try:
        result = await academic_service.fetch_plan(
            jw_base_url=jw_base_url,
            cookies=cookies,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    app_state.event_bus.publish(
        "system",
        "success",
        f"已拉取培养方案：{result['total_categories']} 个大类，{result['pending_count']} 门未完成课程",
    )
    return result


@router.get("/exams")
async def get_exams(
    semester: Annotated[str, Query()] = "",
) -> dict[str, Any]:
    jw_base_url, cookies, proxy_url = _resolve_context()
    try:
        result = await academic_service.fetch_exams(
            jw_base_url=jw_base_url,
            cookies=cookies,
            semester=semester,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    app_state.event_bus.publish(
        "system",
        "success",
        f"已拉取考试安排 {result['total']} 场",
    )
    return result


@router.get("/exams.ics")
async def download_exams_ics(
    semester: Annotated[str, Query()] = "",
) -> Response:
    jw_base_url, cookies, proxy_url = _resolve_context()
    try:
        result = await academic_service.fetch_exams(
            jw_base_url=jw_base_url,
            cookies=cookies,
            semester=semester,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc

    ics_text = build_exams_ics(result["items"])
    return Response(
        content=ics_text,
        media_type="text/calendar; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="suep-exams.ics"'},
    )
