import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlmodel import Session, delete, select

from app.core.db import get_active_profile
from app.core.http_client import create_aiohttp_session, resolve_proxy_url
from app.core.state import app_state
from app.modules.course_selector.eams_client import (
    detect_schedule_conflicts,
    fetch_server_time_offset,
)
from app.modules.course_selector.engine import (
    MIN_INTERVAL_MS,
    DispatchOrder,
    SelectorMode,
    SniperStrategy,
)
from app.modules.course_selector.models import CourseCache, SelectionRun, WishlistItem

router = APIRouter(prefix="/api", tags=["course-selector"])


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_slots(schedule_json: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(schedule_json)
        return data if isinstance(data, list) else []
    except json.JSONDecodeError:
        return []


def _serialize_course(row: CourseCache) -> dict[str, Any]:
    remaining: int | None = None
    if row.std_count is not None and row.limit_count is not None:
        remaining = row.limit_count - row.std_count
    return {
        **row.model_dump(),
        "remaining": remaining,
    }


def _serialize_wishlist_with_conflicts(rows: list[WishlistItem]) -> list[dict[str, Any]]:
    parsed_slots = {row.id: _parse_slots(row.schedule_json) for row in rows if row.id is not None}
    result: list[dict[str, Any]] = []
    for row in rows:
        conflicts: list[dict[str, str]] = []
        if row.status not in ("failed", "skipped") and row.id is not None:
            my_slots = parsed_slots.get(row.id, [])
            for other in rows:
                if (
                    other.id is None
                    or other.id == row.id
                    or other.status in ("failed", "skipped")
                ):
                    continue
                overlaps = detect_schedule_conflicts(my_slots, parsed_slots.get(other.id, []))
                if overlaps:
                    conflicts.append(
                        {
                            "course_id": other.course_id,
                            "course_name": other.course_name,
                            "overlap": "、".join(overlaps),
                        }
                    )
        result.append(
            {
                **row.model_dump(),
                "conflicts": conflicts,
            }
        )
    return result


class SyncCoursesRequest(BaseModel):
    election_profile_id: str | None = None


class WishlistAddRequest(BaseModel):
    election_profile_id: str
    course_id: str
    course_name: str | None = None
    teacher: str | None = None
    credits: float | None = None
    group_name: str = ""


class WishlistUpdateRequest(BaseModel):
    group_name: str | None = None


class WishlistReorderRequest(BaseModel):
    item_ids: list[int]


class SelectorStartRequest(BaseModel):
    mode: SelectorMode = SelectorMode.SNIPER
    dispatch_order: DispatchOrder = DispatchOrder.STRICT
    sniper_strategy: SniperStrategy = SniperStrategy.POLL
    auto_skip_conflicts: bool = False
    interval_ms: int = Field(default=1200, ge=MIN_INTERVAL_MS, le=60000)
    jitter_ms: int = Field(default=300, ge=0, le=5000)
    start_at: str | None = None


@router.get("/courses/discover-profiles")
async def discover_course_profiles() -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()
    try:
        result = await app_state.eams_client.discover_profiles(
            jw_base_url=profile.jw_base_url,
            cookies=cookies,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ValueError, TypeError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    app_state.event_bus.publish(
        "selector",
        "success" if result["rounds"] else "info",
        result["message"],
    )
    return result


@router.post("/courses/sync")
async def sync_courses(payload: SyncCoursesRequest) -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    pid = (payload.election_profile_id or profile.default_profile_id or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="请填写选课轮次 profileId")

    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()
    try:
        entries = await app_state.eams_client.fetch_courses(
            jw_base_url=profile.jw_base_url,
            cookies=cookies,
            profile_id=pid,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ValueError, TypeError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    now = _now_iso()
    with Session(db_engine) as session:
        session.exec(
            delete(CourseCache).where(
                CourseCache.profile_key == profile.key,
                CourseCache.election_profile_id == pid,
            )
        )
        for item in entries:
            session.add(CourseCache(profile_key=profile.key, updated_at=now, **item))
        session.commit()

    app_state.event_bus.publish(
        "selector",
        "success",
        f"已同步轮次 {pid} 的课程池，共 {len(entries)} 门课程（通道：{profile.name}）",
    )
    return {
        "ok": True,
        "profile_key": profile.key,
        "election_profile_id": pid,
        "count": len(entries),
        "updated_at": now,
    }


@router.get("/courses")
async def list_cached_courses(
    keyword: Annotated[str, Query()] = "",
    course_type: Annotated[str, Query()] = "",
    election_profile_id: Annotated[str, Query()] = "",
    only_available: Annotated[bool, Query()] = False,
) -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        stmt = select(CourseCache).where(CourseCache.profile_key == profile.key)
        if election_profile_id.strip():
            stmt = stmt.where(CourseCache.election_profile_id == election_profile_id.strip())
        if course_type.strip():
            stmt = stmt.where(CourseCache.course_type == course_type.strip())
        rows = list(session.exec(stmt.order_by(CourseCache.course_id)).all())
        active_wishlist = list(
            session.exec(
                select(WishlistItem).where(
                    WishlistItem.profile_key == profile.key,
                    WishlistItem.status.notin_(("failed", "skipped")),  # type: ignore[union-attr]
                )
            ).all()
        )

    wishlist_slots = [
        (item, _parse_slots(item.schedule_json)) for item in active_wishlist
    ]
    kw = keyword.strip().lower()
    items = []
    for row in rows:
        if (
            kw
            and kw not in row.name.lower()
            and kw not in row.teacher.lower()
            and kw not in row.course_no.lower()
            and kw not in row.course_id.lower()
        ):
            continue
        serialized = _serialize_course(row)
        if only_available and serialized["remaining"] is not None and serialized["remaining"] <= 0:
            continue
        my_slots = _parse_slots(row.schedule_json)
        wishlist_conflicts: list[dict[str, str]] = []
        if my_slots:
            for wl_item, wl_slots in wishlist_slots:
                if (
                    wl_item.election_profile_id == row.election_profile_id
                    and wl_item.course_id == row.course_id
                ):
                    continue
                if not wl_slots:
                    continue
                overlaps = detect_schedule_conflicts(my_slots, wl_slots)
                if overlaps:
                    wishlist_conflicts.append(
                        {
                            "course_id": wl_item.course_id,
                            "course_name": wl_item.course_name,
                            "overlap": "、".join(overlaps),
                        }
                    )
        serialized["wishlist_conflicts"] = wishlist_conflicts
        items.append(serialized)
    return items


@router.post("/courses/refresh-counts")
async def refresh_course_counts() -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()
    try:
        counts = await app_state.eams_client.fetch_enrollment_counts(
            jw_base_url=profile.jw_base_url,
            cookies=cookies,
            proxy_url=proxy_url,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except (ValueError, TypeError, RuntimeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated = 0
    now = _now_iso()
    with Session(db_engine) as session:
        rows = session.exec(select(CourseCache).where(CourseCache.profile_key == profile.key)).all()
        for row in rows:
            entry = counts.get(row.course_id)
            if entry is not None:
                row.std_count = entry["sc"]
                row.limit_count = entry["lc"]
                row.updated_at = now
                session.add(row)
                updated += 1
        session.commit()

    app_state.event_bus.publish("selector", "info", f"已刷新 {updated} 门课程的实时余量")
    return {"ok": True, "updated": updated, "updated_at": now}


@router.get("/selector/wishlist")
async def get_wishlist() -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        rows = list(
            session.exec(
                select(WishlistItem)
                .where(WishlistItem.profile_key == profile.key)
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )
    return _serialize_wishlist_with_conflicts(rows)


@router.post("/selector/wishlist", status_code=201)
async def add_wishlist_item(payload: WishlistAddRequest) -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    pid = payload.election_profile_id.strip()
    cid = payload.course_id.strip()
    if not pid or not cid:
        raise HTTPException(status_code=400, detail="profileId 和 courseId 不能为空")

    with Session(db_engine) as session:
        existing = session.exec(
            select(WishlistItem).where(
                WishlistItem.profile_key == profile.key,
                WishlistItem.election_profile_id == pid,
                WishlistItem.course_id == cid,
            )
        ).first()
        if existing is not None:
            raise HTTPException(status_code=400, detail="该课程已在心愿单中")

        cached = session.exec(
            select(CourseCache).where(
                CourseCache.profile_key == profile.key,
                CourseCache.election_profile_id == pid,
                CourseCache.course_id == cid,
            )
        ).first()

        current_items = list(
            session.exec(
                select(WishlistItem).where(WishlistItem.profile_key == profile.key)
            ).all()
        )
        next_priority = max((item.priority for item in current_items), default=-1) + 1

        new_item = WishlistItem(
            profile_key=profile.key,
            election_profile_id=pid,
            course_id=cid,
            course_name=cached.name if cached else (payload.course_name or f"课程 {cid}"),
            teacher=cached.teacher if cached else (payload.teacher or ""),
            credits=cached.credits if cached else (payload.credits or 0.0),
            schedule_json=cached.schedule_json if cached else "[]",
            schedule_text=cached.schedule_text if cached else "待定",
            priority=next_priority,
            group_name=payload.group_name.strip()[:24],
            status="pending",
            last_message="",
            updated_at=_now_iso(),
        )
        session.add(new_item)
        session.commit()
        session.refresh(new_item)

        all_rows = list(
            session.exec(
                select(WishlistItem)
                .where(WishlistItem.profile_key == profile.key)
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )

    serialized_list = _serialize_wishlist_with_conflicts(all_rows)
    created = next(item for item in serialized_list if item["id"] == new_item.id)
    if created["conflicts"]:
        names = "、".join(c["course_name"] for c in created["conflicts"])
        app_state.event_bus.publish(
            "selector",
            "warn",
            f"心愿单冲突提醒：《{new_item.course_name}》与《{names}》存在上课时间冲突",
        )
    return created


@router.patch("/selector/wishlist/{item_id}")
async def update_wishlist_item(item_id: int, payload: WishlistUpdateRequest) -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        item = session.get(WishlistItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="心愿单条目不存在")
        if payload.group_name is not None:
            item.group_name = payload.group_name.strip()[:24]
            item.updated_at = _now_iso()
            session.add(item)
            session.commit()
        ordered = list(
            session.exec(
                select(WishlistItem)
                .where(WishlistItem.profile_key == profile.key)
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )
    return _serialize_wishlist_with_conflicts(ordered)


@router.put("/selector/wishlist/reorder")
async def reorder_wishlist(payload: WishlistReorderRequest) -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        rows = list(
            session.exec(
                select(WishlistItem).where(WishlistItem.profile_key == profile.key)
            ).all()
        )
        by_id = {row.id: row for row in rows if row.id is not None}
        order = 0
        for item_id in payload.item_ids:
            row = by_id.pop(item_id, None)
            if row is not None:
                row.priority = order
                row.updated_at = _now_iso()
                session.add(row)
                order += 1
        for remaining_row in by_id.values():
            remaining_row.priority = order
            remaining_row.updated_at = _now_iso()
            session.add(remaining_row)
            order += 1
        session.commit()

        ordered = list(
            session.exec(
                select(WishlistItem)
                .where(WishlistItem.profile_key == profile.key)
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )
    return _serialize_wishlist_with_conflicts(ordered)


@router.delete("/selector/wishlist")
async def clear_wishlist() -> dict[str, Any]:
    if app_state.selector_engine.is_running:
        raise HTTPException(status_code=400, detail="选课引擎运行中，请先停止后再清空心愿单")
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        rows = list(
            session.exec(
                select(WishlistItem).where(WishlistItem.profile_key == profile.key)
            ).all()
        )
        count = len(rows)
        session.exec(delete(WishlistItem).where(WishlistItem.profile_key == profile.key))
        session.commit()
    app_state.event_bus.publish(
        "selector",
        "info",
        f"已清空当前通道心愿单（共 {count} 门）",
    )
    return {"ok": True, "deleted_count": count}


@router.delete("/selector/wishlist/{item_id}")
async def delete_wishlist_item(item_id: int) -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    with Session(db_engine) as session:
        item = session.get(WishlistItem, item_id)
        if item is None:
            raise HTTPException(status_code=404, detail="心愿单条目不存在")
        session.delete(item)
        session.commit()
    return {"ok": True, "deleted_id": item_id}


@router.post("/selector/wishlist/reset-status")
async def reset_wishlist_status() -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        rows = list(
            session.exec(
                select(WishlistItem)
                .where(WishlistItem.profile_key == profile.key)
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )
        now = _now_iso()
        for row in rows:
            row.status = "pending"
            row.last_message = ""
            row.updated_at = now
            session.add(row)
        session.commit()
        for row in rows:
            session.refresh(row)
    return _serialize_wishlist_with_conflicts(rows)


@router.get("/selector/status")
async def get_selector_status() -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    return app_state.selector_engine.status(db_engine, profile.key)


@router.post("/selector/start")
async def start_selector(payload: SelectorStartRequest) -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()
    try:
        return await app_state.selector_engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=proxy_url,
            mode=payload.mode,
            interval_ms=payload.interval_ms,
            jitter_ms=payload.jitter_ms,
            start_at=payload.start_at,
            dispatch_order=payload.dispatch_order,
            sniper_strategy=payload.sniper_strategy,
            auto_skip_conflicts=payload.auto_skip_conflicts,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=401, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/selector/stop")
async def stop_selector() -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    return await app_state.selector_engine.stop(db_engine, profile.key)


@router.get("/selector/runs")
async def list_selector_runs(
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
) -> list[dict[str, Any]]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    with Session(db_engine) as session:
        rows = list(
            session.exec(
                select(SelectionRun)
                .where(SelectionRun.profile_key == profile.key)
                .order_by(SelectionRun.id.desc())  # type: ignore[union-attr]
                .limit(limit)
            ).all()
        )
    return [row.model_dump() for row in rows]


@router.get("/selector/server-time")
async def sync_selector_server_time() -> dict[str, Any]:
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    result = await fetch_server_time_offset(
        jw_base_url=profile.jw_base_url,
        proxy_url=proxy_url,
        is_mock=profile.is_mock,
    )
    if result.get("ok"):
        app_state.selector_engine.time_offset_ms = int(result["offset_ms"])
        app_state.event_bus.publish(
            "selector",
            "info",
            f"已校准服务器时间：偏差 {result['offset_ms']:+d}ms（RTT {result['rtt_ms']}ms）",
        )
    else:
        app_state.event_bus.publish(
            "selector",
            "warn",
            f"服务器时间校准失败：{result.get('error')}",
        )
    return result


@router.post("/selector/preflight")
async def run_selector_preflight() -> dict[str, Any]:
    """Run 4-point pre-flight check: auth, server time, profile activation, and seat counts."""
    db_engine = app_state.ensure_db()
    profile = get_active_profile(db_engine)
    proxy_url = resolve_proxy_url(
        profile,
        app_state.vpn_manager.is_connected,
        app_state.vpn_manager.socks_url,
    )
    cookies = app_state.auth_manager.get_cookies()

    # 1. Verify session cookie
    auth_result = await app_state.auth_manager.verify_session(
        jw_base_url=profile.jw_base_url,
        proxy_url=proxy_url,
    )

    # 2. Sync server time offset
    server_time = await fetch_server_time_offset(
        jw_base_url=profile.jw_base_url,
        proxy_url=proxy_url,
        is_mock=profile.is_mock,
    )
    if server_time.get("ok"):
        app_state.selector_engine.time_offset_ms = int(server_time["offset_ms"])

    with Session(db_engine) as session:
        pending_items = list(
            session.exec(
                select(WishlistItem)
                .where(
                    WishlistItem.profile_key == profile.key,
                    WishlistItem.status.in_(("pending", "running")),
                )
                .order_by(WishlistItem.priority, WishlistItem.id)
            ).all()
        )
    unique_pids = list(dict.fromkeys(item.election_profile_id for item in pending_items))

    # 3. Activate all involved profileIds
    activation: dict[str, Any] = {
        "ok": False,
        "profile_ids": unique_pids,
        "message": "心愿单暂无待抢轮次",
    }
    if not auth_result.get("valid"):
        activation["message"] = "会话无效，已跳过轮次激活检查"
    elif unique_pids:
        async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=8.0) as session:
            ok, _code, msg = await app_state.eams_client.activate_profiles(
                session, profile.jw_base_url, cookies, unique_pids
            )
        activation = {
            "ok": ok,
            "profile_ids": unique_pids,
            "message": f"已激活 {len(unique_pids)} 个轮次" if ok else msg,
        }

    # 4. Check real-time seat availability for pending wishlist items
    wishlist_serialized = _serialize_wishlist_with_conflicts(pending_items)
    conflict_items = sum(1 for item in wishlist_serialized if item["conflicts"])
    items_report: list[dict[str, Any]] = []
    available_count = 0
    full_count = 0
    unknown_count = 0
    counts_error: str | None = None
    counts_map: dict[str, dict[str, int]] = {}

    if auth_result.get("valid") and pending_items:
        try:
            counts_map = await app_state.eams_client.fetch_enrollment_counts(
                jw_base_url=profile.jw_base_url,
                cookies=cookies,
                proxy_url=proxy_url,
            )
            now = _now_iso()
            with Session(db_engine) as session:
                cached_rows = session.exec(
                    select(CourseCache).where(CourseCache.profile_key == profile.key)
                ).all()
                for row in cached_rows:
                    entry = counts_map.get(row.course_id)
                    if entry is not None:
                        row.std_count = entry["sc"]
                        row.limit_count = entry["lc"]
                        row.updated_at = now
                        session.add(row)
                session.commit()
        except (PermissionError, RuntimeError, ValueError, TypeError) as exc:
            counts_error = str(exc)

    for item in pending_items:
        cinfo = counts_map.get(item.course_id)
        if cinfo is not None:
            sc, lc = int(cinfo["sc"]), int(cinfo["lc"])
            rem = lc - sc
            avail = rem > 0
            if avail:
                available_count += 1
            else:
                full_count += 1
        else:
            sc = lc = rem = None
            avail = None
            unknown_count += 1
        items_report.append(
            {
                "id": item.id,
                "election_profile_id": item.election_profile_id,
                "course_id": item.course_id,
                "course_name": item.course_name,
                "group_name": item.group_name,
                "std_count": sc,
                "limit_count": lc,
                "remaining": rem,
                "available": avail,
            }
        )

    app_state.event_bus.publish(
        "selector",
        "success" if (auth_result.get("valid") and (not unique_pids or activation["ok"])) else "warn",
        f"战前体检完成：会话{'有效' if auth_result.get('valid') else '无效'}，"
        f"待抢 {len(pending_items)} 门（有余量 {available_count} / 已满 {full_count}）",
    )

    return {
        "ok": bool(auth_result.get("valid")) and (not unique_pids or bool(activation["ok"])),
        "auth": {
            "valid": bool(auth_result.get("valid")),
            "code": auth_result.get("code", ""),
            "message": auth_result.get("message", ""),
        },
        "server_time": server_time,
        "activation": activation,
        "counts_error": counts_error,
        "summary": {
            "total_pending": len(pending_items),
            "available_count": available_count,
            "full_count": full_count,
            "unknown_count": unknown_count,
            "conflict_items": conflict_items,
        },
        "items": items_report,
    }
