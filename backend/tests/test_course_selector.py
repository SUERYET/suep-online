import asyncio
import json
import socket
import sqlite3
import threading
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
import uvicorn
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, select

from app.core.db import EndpointProfile, init_db
from app.core.events import EventBus
from app.core.state import app_state
from app.modules.course_selector.eams_client import (
    EamsClient,
    SelectionOutcome,
    classify_selection_response,
    detect_schedule_conflicts,
    extract_std_count_params,
    fix_nonstandard_json,
    format_week_state,
    parse_eams_json,
    parse_election_profiles_html,
)
from app.modules.course_selector.engine import (
    CourseSelectorEngine,
    DispatchOrder,
    SelectorMode,
    SelectorState,
    SniperStrategy,
    build_dispatch_queue,
)
from app.modules.course_selector.mock_eams import mock_eams_router, mock_eams_state
from app.modules.course_selector.models import WishlistItem
from app.modules.course_selector.router import router as selector_router


def test_parse_election_profiles_html() -> None:
    sample_html = """
    <div class="box">
      <h3>2026-2027学年通识选修轮次</h3>
      <div>时间：2026-12-24 09:00 ~ 2026-12-28 22:00</div>
      <h4>注意事项</h4>
      <p>请在规定时间内选课</p>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1776">进入选课</a>
      <a href="/eams/stdElectCourse!data.action?profileId=1776">查看</a>
    </div>
    <div class="box">
      <div class="card-title">体育专项补选</div>
      <strong>注意事项</strong>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1777">进入选课</a>
    </div>
    """
    rounds = parse_election_profiles_html(sample_html)
    assert len(rounds) == 2
    assert rounds[0]["profile_id"] == "1776"
    assert "通识选修" in rounds[0]["name"]
    assert "2026-12-24 09:00" in rounds[0]["time_range"]
    assert rounds[1]["profile_id"] == "1777"
    assert rounds[1]["name"] == "体育专项补选"

    assert parse_election_profiles_html("<html><body>当前没有开放选课</body></html>") == []


def test_parse_shiep_four_sections_skips_notice_and_limit_headings() -> None:
    shiep_html = """
    <div class="round">
      <h3>2026-2027学年第二学期线上通识选修课</h3>
      <h4>选课限制</h4>
      <p>最多选2门</p>
      <h4>注意事项</h4>
      <div>2026-12-25 14:00 - 2026-12-25 16:00</div>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1896">进入选课</a>
    </div>
    <div class="round">
      <h3>2026-2027学年第二学期交叉融合课</h3>
      <h4>选课限制</h4>
      <h4>注意事项</h4>
      <div>2026-12-25 14:00 - 2026-12-25 16:00</div>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1898">进入选课</a>
    </div>
    <div class="round">
      <h3>2026-2027学年第二学期通识选修课</h3>
      <h4>选课限制</h4>
      <h4>注意事项</h4>
      <div>2026-12-25 14:00 - 2026-12-25 16:00</div>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1895">进入选课</a>
    </div>
    <div class="round">
      <h3>2026-2027学年第二学期选课</h3>
      <h4>选课限制</h4>
      <h4>注意事项</h4>
      <div>2026-12-26 13:00 - 2026-12-26 15:00</div>
      <a href="/eams/stdElectCourse!defaultPage.action?electionProfile.id=1893">进入选课</a>
    </div>
    """
    rounds = parse_election_profiles_html(shiep_html)
    assert [r["profile_id"] for r in rounds] == ["1896", "1898", "1895", "1893"]
    assert rounds[0]["category"] == "线上通识选修课"
    assert "线上通识选修课" in rounds[0]["name"]
    assert rounds[1]["category"] == "交叉融合课"
    assert "交叉融合课" in rounds[1]["name"]
    assert rounds[2]["category"] == "通识选修课"
    assert "通识选修课" in rounds[2]["name"]
    assert rounds[3]["category"] == "专业/主选课"
    assert "选课限制" not in rounds[3]["name"]
    assert "注意事项" not in rounds[3]["name"]


def test_format_week_state_and_disjoint_conflict() -> None:
    w_1_16 = "01111111111111111000000000000000000000000000000000000"
    w_11_15_odd = "00000000000101010000000000000000000000000000000000000"
    w_1_8 = "01111111100000000000000000000000000000000000000000000"
    w_9_16 = "00000000011111111000000000000000000000000000000000000"

    assert format_week_state(w_1_16) == "1-16周"
    assert format_week_state(w_11_15_odd) == "11-15单周"
    assert format_week_state(w_1_8) == "1-8周"
    assert format_week_state(w_9_16) == "9-16周"
    assert format_week_state("1-16周") == "1-16周"

    # Disjoint weeks (1-8 vs 9-16) on same weekday/units do NOT conflict
    slot_a = [{"weekDay": 4, "startUnit": 3, "endUnit": 4, "weekState": w_1_8}]
    slot_b = [{"weekDay": 4, "startUnit": 3, "endUnit": 4, "weekState": w_9_16}]
    slot_c = [{"weekDay": 4, "startUnit": 3, "endUnit": 4, "weekState": w_1_16}]
    assert detect_schedule_conflicts(slot_a, slot_b) == []
    assert detect_schedule_conflicts(slot_a, slot_c) == ["周四 3-4节"]


def test_extract_std_count_params() -> None:
    html = """
    <script>
      var countUrl = '/eams/stdElectCourse!queryStdCount.action?projectId=1&amp;semesterId=424';
    </script>
    """
    assert extract_std_count_params(html, "1893") == {"projectId": "1", "semesterId": "424"}

    html2 = "var opts = {projectId: '1', semesterId: '424'};"
    assert extract_std_count_params(html2, "1893") == {
        "projectId": "1",
        "semesterId": "424",
        "profileId": "1893",
    }


def test_fix_nonstandard_json_and_parse() -> None:
    raw = "var lessonJSONs = [{id:1001,name:'AI, intro: basics',credits:2.0,open:true}];"
    fixed = fix_nonstandard_json(raw[raw.index("[") : raw.rindex("]") + 1])
    assert '"id":1001' in fixed
    parsed = parse_eams_json(raw, expect="array")
    assert len(parsed) == 1
    assert parsed[0]["name"] == "AI, intro: basics"
    assert parsed[0]["open"] is True


def test_detect_schedule_conflicts() -> None:
    slot_a = [{"weekDay": 1, "startUnit": 3, "endUnit": 4}]
    slot_b = [{"weekDay": 1, "startUnit": 4, "endUnit": 5}]
    slot_c = [{"weekDay": 2, "startUnit": 3, "endUnit": 4}]

    assert detect_schedule_conflicts(slot_a, slot_b) == ["周一 第4节"]
    assert detect_schedule_conflicts(slot_a, slot_c) == []


def test_classify_selection_response() -> None:
    assert classify_selection_response(302, "")[0] == SelectionOutcome.COOKIE_EXPIRED
    assert classify_selection_response(503, "")[0] == SelectionOutcome.RATE_LIMITED
    assert classify_selection_response(200, "您已经选过该课程")[0] == SelectionOutcome.ALREADY_SELECTED
    assert classify_selection_response(200, "请不要过快点击")[0] == SelectionOutcome.RATE_LIMITED
    assert classify_selection_response(200, "操作失败:当前选课不开放")[0] == SelectionOutcome.NOT_OPEN
    assert classify_selection_response(200, "选课失败：时间冲突")[0] == SelectionOutcome.CONFLICT
    assert classify_selection_response(200, "选课失败：人数已满")[0] == SelectionOutcome.FAILED
    assert classify_selection_response(200, "选课成功：《人工智能导论》")[0] == SelectionOutcome.SUCCESS
    assert classify_selection_response(200, "操作失败:不在选课时间内")[0] == SelectionOutcome.NOT_OPEN

    outcome_js, msg_js = classify_selection_response(
        200,
        '体育4(羽毛球）[7000193.08]选课成功 '
        'if(window.electCourseTable){ jQuery("#plan-termCreditsCons-elected").html("0"); }'
        '<script>alert("hi")</script>',
    )
    assert outcome_js == SelectionOutcome.SUCCESS
    assert msg_js == "体育4(羽毛球）[7000193.08]选课成功"
    assert "electCourseTable" not in msg_js
    assert "alert" not in msg_js

    outcome_fail, msg_fail = classify_selection_response(
        200,
        "操作失败:目前人数已经达到本次选课的百分比上限 "
        "if(window.electCourseTable){ }",
    )
    assert outcome_fail == SelectionOutcome.FAILED
    assert msg_fail == "操作失败:目前人数已经达到本次选课的百分比上限"


def _start_ephemeral_mock_server() -> tuple[uvicorn.Server, threading.Thread, str]:
    mock_app = FastAPI()
    mock_app.include_router(mock_eams_router)

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()

    config = uvicorn.Config(mock_app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    deadline = time.time() + 5.0
    while not server.started and time.time() < deadline:
        time.sleep(0.05)

    return server, thread, f"http://127.0.0.1:{port}/api/mock/eams"


async def test_mock_eams_sync_sniper_and_cookie_expired(tmp_path: Path) -> None:
    mock_eams_state.reset()
    server, thread, mock_base_url = _start_ephemeral_mock_server()
    try:
        db_engine = init_db(db_path=tmp_path / "selector_test.db")
        profile = EndpointProfile(
            key="local_mock_test",
            name="Mock Test",
            jw_base_url=mock_base_url,
            default_profile_id="202601",
            use_vpn=False,
            is_mock=True,
        )
        cookies = {"JSESSIONID": "MOCK_TEST_COOKIE"}

        # 0. Discover open election profiles from Mock EAMS entry HTML
        client = EamsClient()
        discovered = await client.discover_profiles(mock_base_url, cookies)
        assert discovered["ok"] is True
        assert [r["profile_id"] for r in discovered["rounds"]] == ["202601", "202602"]

        mock_eams_state.selection_open = False
        closed = await client.discover_profiles(mock_base_url, cookies)
        assert closed["rounds"] == []
        mock_eams_state.selection_open = True

        # 1. Sync non-standard JS literal course list from Mock EAMS
        courses = await client.fetch_courses(mock_base_url, cookies, "202601")
        assert len(courses) == 7
        target_full = next(c for c in courses if c["course_id"] == "100102")
        assert target_full["std_count"] == target_full["limit_count"]

        # Verify conflict pair in mock seed
        c101 = next(c for c in courses if c["course_id"] == "100101")
        c103 = next(c for c in courses if c["course_id"] == "100103")
        assert detect_schedule_conflicts(
            json.loads(c101["schedule_json"]), json.loads(c103["schedule_json"])
        ) == ["周一 3-4节"]

        # 2. Enforce minimum interval safety floor
        bus = EventBus()
        engine = CourseSelectorEngine(event_bus=bus, eams_client=client)
        with Session(db_engine) as session:
            item = WishlistItem(
                profile_key=profile.key,
                election_profile_id="202601",
                course_id="100102",
                course_name=target_full["name"],
                priority=0,
                status="pending",
            )
            session.add(item)
            session.commit()

        with pytest.raises(ValueError, match="不能低于 1000ms"):
            await engine.start(
                db_engine=db_engine,
                profile=profile,
                cookies=cookies,
                proxy_url=None,
                mode=SelectorMode.SNIPER,
                interval_ms=200,
            )

        # 3. Sniper mode catches seat released on 2nd attempt
        mock_eams_state.auto_release_after_attempts = 2
        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=None,
            mode=SelectorMode.SNIPER,
            interval_ms=1000,
            jitter_ms=0,
        )
        deadline = time.time() + 6.0
        while engine.is_running and time.time() < deadline:
            await asyncio.sleep(0.1)

        assert engine.state == SelectorState.SUCCESS
        assert engine.succeeded_count == 1
        assert engine.attempts == 2
        events = bus.recent(limit=30, channel="selector")
        assert any(e.data and e.data.get("action") == "course_selected" for e in events)

        # 4. Cookie expired pauses engine and preserves pending wishlist item
        mock_eams_state.force_cookie_expired = True
        with Session(db_engine) as session:
            item2 = WishlistItem(
                profile_key=profile.key,
                election_profile_id="202601",
                course_id="100104",
                course_name="碳中和与新能源技术",
                priority=1,
                status="pending",
            )
            session.add(item2)
            session.commit()

        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=None,
            mode=SelectorMode.SNIPER,
            interval_ms=1000,
            jitter_ms=0,
        )
        deadline = time.time() + 5.0
        while engine.is_running and time.time() < deadline:
            await asyncio.sleep(0.1)

        assert engine.state == SelectorState.COOKIE_EXPIRED
        with Session(db_engine) as session:
            still_pending = session.exec(
                select(WishlistItem).where(
                    WishlistItem.profile_key == profile.key,
                    WishlistItem.course_id == "100104",
                )
            ).one()
            assert still_pending.status == "pending"

        # 5. Engine reset restores IDLE and zeroes all counters
        await engine.reset()
        reset_status = engine.status(db_engine, profile.key)
        assert reset_status["state"] == SelectorState.IDLE.value
        assert reset_status["attempts"] == 0
        assert reset_status["succeeded_count"] == 0
        assert reset_status["failed_count"] == 0
        assert reset_status["current_course"] is None
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
        mock_eams_state.reset()


def test_init_db_migrates_group_name_idempotently(tmp_path: Path) -> None:
    db_file = tmp_path / "legacy.db"
    conn = sqlite3.connect(db_file)
    conn.execute(
        """
        CREATE TABLE wishlist_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            profile_key TEXT NOT NULL,
            election_profile_id TEXT NOT NULL,
            course_id TEXT NOT NULL,
            course_name TEXT NOT NULL,
            teacher TEXT NOT NULL DEFAULT '',
            credits REAL NOT NULL DEFAULT 0.0,
            schedule_json TEXT NOT NULL DEFAULT '[]',
            schedule_text TEXT NOT NULL DEFAULT '',
            priority INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'pending',
            last_message TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL DEFAULT ''
        )
        """
    )
    conn.execute(
        "INSERT INTO wishlist_items (profile_key, election_profile_id, course_id, course_name) "
        "VALUES ('local_mock', '202601', '100101', '旧库课程')"
    )
    conn.commit()
    conn.close()

    engine = init_db(db_path=db_file)
    init_db(db_path=db_file)  # Second call must be idempotent.
    with Session(engine) as session:
        item = session.exec(select(WishlistItem)).one()
        assert item.course_name == "旧库课程"
        assert item.group_name == ""


def test_build_dispatch_queue_strict_vs_interleaved() -> None:
    items = [
        WishlistItem(id=1, profile_key="p", election_profile_id="A", course_id="a1", course_name="A1", priority=0),
        WishlistItem(id=2, profile_key="p", election_profile_id="A", course_id="a2", course_name="A2", priority=1),
        WishlistItem(id=3, profile_key="p", election_profile_id="B", course_id="b1", course_name="B1", priority=2),
        WishlistItem(id=4, profile_key="p", election_profile_id="B", course_id="b2", course_name="B2", priority=3),
    ]
    strict_ids = [e["course_id"] for e in build_dispatch_queue(items, DispatchOrder.STRICT)]
    inter_ids = [e["course_id"] for e in build_dispatch_queue(items, DispatchOrder.INTERLEAVED)]
    assert strict_ids == ["a1", "a2", "b1", "b2"]
    assert inter_ids == ["a1", "b1", "a2", "b2"]


async def test_backup_group_conflict_autoskip_monitor_prewarm_and_preflight(tmp_path: Path) -> None:
    mock_eams_state.reset()
    server, thread, mock_base_url = _start_ephemeral_mock_server()
    try:
        db_engine = init_db(db_path=tmp_path / "polish_test.db")
        profile = EndpointProfile(
            key="local_mock_polish",
            name="Mock Polish",
            jw_base_url=mock_base_url,
            default_profile_id="202601",
            use_vpn=False,
            is_mock=True,
        )
        cookies = {"JSESSIONID": "MOCK_POLISH_COOKIE"}
        client = EamsClient()
        bus = EventBus()
        engine = CourseSelectorEngine(event_bus=bus, eams_client=client)

        courses_01 = await client.fetch_courses(mock_base_url, cookies, "202601")
        courses_02 = await client.fetch_courses(mock_base_url, cookies, "202602")
        c101 = next(c for c in courses_01 if c["course_id"] == "100101")
        c103 = next(c for c in courses_01 if c["course_id"] == "100103")
        c105 = next(c for c in courses_01 if c["course_id"] == "100105")
        c201 = next(c for c in courses_02 if c["course_id"] == "200201")

        # 1. Backup group + time-conflict auto-skip
        with Session(db_engine) as session:
            session.add(
                WishlistItem(
                    profile_key=profile.key,
                    election_profile_id="202601",
                    course_id="100101",
                    course_name=c101["name"],
                    schedule_json=c101["schedule_json"],
                    priority=0,
                    group_name="体育备选",
                    status="pending",
                )
            )
            session.add(
                WishlistItem(
                    profile_key=profile.key,
                    election_profile_id="202601",
                    course_id="100105",
                    course_name=c105["name"],
                    schedule_json=c105["schedule_json"],
                    priority=1,
                    group_name="体育备选",
                    status="pending",
                )
            )
            session.add(
                WishlistItem(
                    profile_key=profile.key,
                    election_profile_id="202601",
                    course_id="100103",
                    course_name=c103["name"],
                    schedule_json=c103["schedule_json"],
                    priority=2,
                    status="pending",
                )
            )
            session.commit()

        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=None,
            mode=SelectorMode.SNIPER,
            interval_ms=1000,
            jitter_ms=0,
            dispatch_order=DispatchOrder.STRICT,
            sniper_strategy=SniperStrategy.POLL,
            auto_skip_conflicts=True,
        )
        deadline = time.time() + 6.0
        while engine.is_running and time.time() < deadline:
            await asyncio.sleep(0.1)

        assert engine.state == SelectorState.SUCCESS
        assert engine.attempts == 1
        assert engine.succeeded_count == 1
        with Session(db_engine) as session:
            rows = {
                r.course_id: r
                for r in session.exec(
                    select(WishlistItem).where(WishlistItem.profile_key == profile.key)
                ).all()
            }
            assert rows["100101"].status == "success"
            assert rows["100105"].status == "skipped"
            assert "同备选组" in rows["100105"].last_message
            assert rows["100103"].status == "skipped"
            assert "时间冲突" in rows["100103"].last_message

        # 2. Monitor strategy waits with 0 POST attempts while full, then grabs on release
        mock_eams_state.reset()
        mock_eams_state.auto_release_after_attempts = 0
        with Session(db_engine) as session:
            session.add(
                WishlistItem(
                    profile_key=profile.key,
                    election_profile_id="202602",
                    course_id="200201",
                    course_name=c201["name"],
                    schedule_json=c201["schedule_json"],
                    priority=3,
                    status="pending",
                )
            )
            session.commit()

        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=None,
            mode=SelectorMode.SNIPER,
            interval_ms=1000,
            jitter_ms=0,
            sniper_strategy=SniperStrategy.MONITOR,
        )
        await asyncio.sleep(0.4)
        assert engine.poll_cycles >= 1
        assert engine.attempts == 0

        # Release a seat in Mock EAMS and wait for monitor to grab it automatically
        _, course_obj = mock_eams_state.find_course("200201")
        assert course_obj is not None
        course_obj["stdCount"] = max(0, int(course_obj["limitCount"]) - 1)
        deadline = time.time() + 5.0
        while engine.is_running and time.time() < deadline:
            await asyncio.sleep(0.1)

        assert engine.state == SelectorState.SUCCESS
        assert engine.succeeded_count == 1
        assert engine.attempts == 1

        # 3. Scheduled mode pre-warm activates context before start_at
        mock_eams_state.reset()
        with Session(db_engine) as session:
            item = session.exec(
                select(WishlistItem).where(
                    WishlistItem.profile_key == profile.key,
                    WishlistItem.course_id == "100101",
                )
            ).one()
            item.status = "pending"
            session.add(item)
            session.commit()

        start_at = (datetime.now(UTC) + timedelta(seconds=1.2)).isoformat()
        await engine.start(
            db_engine=db_engine,
            profile=profile,
            cookies=cookies,
            proxy_url=None,
            mode=SelectorMode.SCHEDULED,
            interval_ms=1000,
            jitter_ms=0,
            start_at=start_at,
        )
        await asyncio.sleep(0.4)
        assert engine.prewarmed is True
        deadline = time.time() + 5.0
        while engine.is_running and time.time() < deadline:
            await asyncio.sleep(0.1)
        assert engine.state == SelectorState.SUCCESS
        assert engine.succeeded_count == 1

        # 4. Pre-flight endpoint against Mock EAMS
        old_db = app_state.db_engine
        old_cookies = dict(app_state.auth_manager._cookies)
        app_state.db_engine = db_engine
        app_state.auth_manager._cookies = dict(cookies)
        with Session(db_engine) as session:
            for existing in session.exec(select(EndpointProfile)).all():
                existing.is_active = False
                session.add(existing)
            mock_p = EndpointProfile(
                key="local_mock_preflight",
                name="Mock Preflight",
                jw_base_url=mock_base_url,
                default_profile_id="202601",
                use_vpn=False,
                is_mock=True,
                is_active=True,
            )
            session.add(mock_p)
            session.add(
                WishlistItem(
                    profile_key=mock_p.key,
                    election_profile_id="202601",
                    course_id="100102",
                    course_name="满员测试课程",
                    status="pending",
                )
            )
            session.commit()
        try:
            test_app = FastAPI()
            test_app.include_router(selector_router)
            with TestClient(test_app) as tc:
                resp = tc.post("/api/selector/preflight")
                assert resp.status_code == 200
                data = resp.json()
                assert data["ok"] is True
                assert data["auth"]["valid"] is True
                assert data["activation"]["ok"] is True
                assert data["summary"]["total_pending"] == 1
                assert data["summary"]["full_count"] == 1
        finally:
            app_state.db_engine = old_db
            app_state.auth_manager._cookies = old_cookies
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
        mock_eams_state.reset()
