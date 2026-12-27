# SPDX-License-Identifier: GPL-3.0-only
# SUEP Online - https://github.com/sueryet/suep-online
# Personal single-student course selector. Keep MIN_INTERVAL_MS >= 1000ms intact;
# do not adapt for multi-account batch sniping or paid closed-source resale.

import asyncio
import json
import random
from collections import defaultdict, deque
from datetime import UTC, datetime, timedelta
from enum import StrEnum
from typing import Any

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from app.core.db import EndpointProfile, get_app_settings
from app.core.events import EventBus
from app.core.http_client import create_aiohttp_session
from app.core.notify import send_webhook_notification
from app.modules.course_selector.eams_client import (
    EamsClient,
    SelectionOutcome,
    detect_schedule_conflicts,
)
from app.modules.course_selector.models import SelectionRun, WishlistItem

MIN_INTERVAL_MS = 1000
MAX_BACKOFF_MULTIPLIER = 8.0
MAX_SCHEDULED_ERRORS = 5
PREWARM_LEAD_SECONDS = 15.0


class SelectorState(StrEnum):
    IDLE = "idle"
    WAITING_SCHEDULE = "waiting_schedule"
    RUNNING = "running"
    PAUSED = "paused"
    SUCCESS = "success"
    COOKIE_EXPIRED = "cookie_expired"
    ERROR = "error"


class SelectorMode(StrEnum):
    SCHEDULED = "scheduled"
    SNIPER = "sniper"


class DispatchOrder(StrEnum):
    STRICT = "strict"
    INTERLEAVED = "interleaved"


class SniperStrategy(StrEnum):
    POLL = "poll"
    MONITOR = "monitor"


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _parse_start_at(raw: str | None) -> datetime | None:
    if not raw or not raw.strip():
        return None
    text = raw.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        return dt.astimezone()
    return dt


def _parse_slots(schedule_json: str) -> list[dict[str, Any]]:
    try:
        data = json.loads(schedule_json)
        return data if isinstance(data, list) else []
    except (json.JSONDecodeError, TypeError):
        return []


def _to_entry(item: WishlistItem) -> dict[str, Any]:
    assert item.id is not None
    return {
        "id": item.id,
        "election_profile_id": item.election_profile_id,
        "course_id": item.course_id,
        "course_name": item.course_name,
        "group_name": (item.group_name or "").strip(),
        "slots": _parse_slots(item.schedule_json),
    }


def build_dispatch_queue(
    items: list[WishlistItem],
    dispatch_order: DispatchOrder = DispatchOrder.STRICT,
) -> deque[dict[str, Any]]:
    """Build submission queue respecting strict global priority or cross-round interleaving."""
    if dispatch_order == DispatchOrder.STRICT:
        return deque(_to_entry(item) for item in items)

    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for item in items:
        grouped[item.election_profile_id].append(_to_entry(item))

    queue: deque[dict[str, Any]] = deque()
    max_len = max((len(v) for v in grouped.values()), default=0)
    for idx in range(max_len):
        for group in grouped.values():
            if idx < len(group):
                queue.append(group[idx])
    return queue


def _requeue_near_front(queue: deque[dict[str, Any]], entry: dict[str, Any]) -> None:
    """Re-insert transient failure at position #2 so high-priority items recover fast."""
    if queue:
        head = queue.popleft()
        queue.appendleft(entry)
        queue.appendleft(head)
    else:
        queue.append(entry)


class CourseSelectorEngine:
    """Single-student asynchronous course selection state machine."""

    def __init__(self, event_bus: EventBus, eams_client: EamsClient | None = None) -> None:
        self.event_bus = event_bus
        self.eams_client = eams_client or EamsClient()

        self.state: SelectorState = SelectorState.IDLE
        self.mode: SelectorMode = SelectorMode.SNIPER
        self.dispatch_order: DispatchOrder = DispatchOrder.STRICT
        self.sniper_strategy: SniperStrategy = SniperStrategy.POLL
        self.auto_skip_conflicts: bool = False
        self.prewarmed: bool = False
        self.poll_cycles: int = 0

        self.interval_ms: int = 1200
        self.jitter_ms: int = 300
        self.start_at: str | None = None
        self.attempts: int = 0
        self.succeeded_count: int = 0
        self.failed_count: int = 0
        self.current_course: str | None = None
        self.last_error: str | None = None
        self.started_at: str | None = None
        self.profile_key: str | None = None
        self.recovered_items: int = 0
        self.time_offset_ms: int = 0
        self.current_run_id: int | None = None

        self._task: asyncio.Task[None] | None = None
        self._bg_tasks: set[asyncio.Task[None]] = set()
        self._stop_event = asyncio.Event()
        self._lock = asyncio.Lock()

    @property
    def is_running(self) -> bool:
        return self._task is not None and not self._task.done()

    def _create_run_record(
        self,
        db_engine: Engine,
        profile_key: str,
        mode: SelectorMode,
        interval_ms: int,
        jitter_ms: int,
    ) -> int | None:
        with Session(db_engine) as session:
            run = SelectionRun(
                profile_key=profile_key,
                mode=mode.value,
                state=self.state.value,
                interval_ms=interval_ms,
                jitter_ms=jitter_ms,
                started_at=self.started_at or _now_iso(),
            )
            session.add(run)
            session.commit()
            session.refresh(run)
            return run.id

    def _finalize_run_record(self, db_engine: Engine, run_id: int | None) -> None:
        if run_id is None:
            return
        with Session(db_engine) as session:
            run = session.get(SelectionRun, run_id)
            if run is None:
                return
            run.state = self.state.value
            run.attempts = self.attempts
            run.succeeded_count = self.succeeded_count
            run.failed_count = self.failed_count
            run.last_error = self.last_error or ""
            run.ended_at = _now_iso()
            session.add(run)
            session.commit()

    def _spawn_webhook(self, db_engine: Engine, title: str, content: str) -> None:
        settings_map = get_app_settings(db_engine)
        if not settings_map.get("webhook_enabled") or not settings_map.get("webhook_url"):
            return
        url = str(settings_map["webhook_url"])

        async def _send() -> None:
            ok, msg = await send_webhook_notification(url, title, content)
            self.event_bus.publish(
                "selector",
                "info" if ok else "warn",
                f"Webhook 推送：{msg}",
            )

        task = asyncio.create_task(_send())
        self._bg_tasks.add(task)
        task.add_done_callback(self._bg_tasks.discard)

    def _update_item(
        self,
        db_engine: Engine,
        item_id: int,
        status: str,
        last_message: str,
    ) -> None:
        with Session(db_engine) as session:
            item = session.get(WishlistItem, item_id)
            if item is None:
                return
            item.status = status
            item.last_message = last_message
            item.updated_at = _now_iso()
            session.add(item)
            session.commit()

    def _prune_after_success(
        self,
        db_engine: Engine,
        queue: deque[dict[str, Any]],
        selected: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """Remove same-backup-group items and conflicting items from remaining queue."""
        kept: deque[dict[str, Any]] = deque()
        skipped: list[dict[str, Any]] = []
        selected_group = str(selected.get("group_name") or "").strip()
        selected_slots: list[dict[str, Any]] = selected.get("slots") or []
        selected_name = str(selected.get("course_name") or selected.get("course_id"))

        while queue:
            other = queue.popleft()
            reason: str | None = None
            if selected_group and str(other.get("group_name") or "").strip() == selected_group:
                reason = f"同备选组「{selected_group}」已有《{selected_name}》选上，自动跳过"
            elif self.auto_skip_conflicts and selected_slots and other.get("slots"):
                overlaps = detect_schedule_conflicts(selected_slots, other["slots"])
                if overlaps:
                    reason = f"与已选课程《{selected_name}》时间冲突（{'、'.join(overlaps)}），自动跳过"

            if reason is not None:
                self._update_item(db_engine, int(other["id"]), "skipped", reason)
                self.event_bus.publish(
                    "selector",
                    "info",
                    f"[{other['course_id']}] {other['course_name']} → {reason}",
                )
                skipped.append(other)
            else:
                kept.append(other)

        queue.extend(kept)
        return skipped

    def _count_wishlist(self, db_engine: Engine | None, profile_key: str | None) -> dict[str, int]:
        empty = {
            "total": 0,
            "pending": 0,
            "running": 0,
            "success": 0,
            "failed": 0,
            "skipped": 0,
        }
        if db_engine is None or not profile_key:
            return empty
        with Session(db_engine) as session:
            rows = session.exec(
                select(WishlistItem).where(WishlistItem.profile_key == profile_key)
            ).all()
        counts = dict(empty)
        counts["total"] = len(rows)
        for row in rows:
            if row.status in counts:
                counts[row.status] += 1
        return counts

    def status(
        self,
        db_engine: Engine | None = None,
        profile_key: str | None = None,
    ) -> dict[str, Any]:
        target_key = profile_key or self.profile_key
        return {
            "state": self.state.value,
            "running": self.is_running,
            "mode": self.mode.value,
            "dispatch_order": self.dispatch_order.value,
            "sniper_strategy": self.sniper_strategy.value,
            "auto_skip_conflicts": self.auto_skip_conflicts,
            "prewarmed": self.prewarmed,
            "poll_cycles": self.poll_cycles,
            "interval_ms": self.interval_ms,
            "jitter_ms": self.jitter_ms,
            "start_at": self.start_at,
            "attempts": self.attempts,
            "succeeded_count": self.succeeded_count,
            "failed_count": self.failed_count,
            "current_course": self.current_course,
            "last_error": self.last_error,
            "started_at": self.started_at,
            "profile_key": target_key,
            "min_interval_ms": MIN_INTERVAL_MS,
            "recovered_items": self.recovered_items,
            "time_offset_ms": self.time_offset_ms,
            "wishlist_counts": self._count_wishlist(db_engine, target_key),
        }

    async def start(
        self,
        db_engine: Engine,
        profile: EndpointProfile,
        cookies: dict[str, str],
        proxy_url: str | None,
        mode: SelectorMode = SelectorMode.SNIPER,
        interval_ms: int = 1200,
        jitter_ms: int = 300,
        start_at: str | None = None,
        dispatch_order: DispatchOrder = DispatchOrder.STRICT,
        sniper_strategy: SniperStrategy = SniperStrategy.POLL,
        auto_skip_conflicts: bool = False,
    ) -> dict[str, Any]:
        async with self._lock:
            if self.is_running:
                raise ValueError("选课引擎已在运行中，请先停止当前任务")
            if interval_ms < MIN_INTERVAL_MS:
                raise ValueError(f"为保护教务系统与账号安全，请求间隔不能低于 {MIN_INTERVAL_MS}ms")
            if jitter_ms < 0 or jitter_ms > 5000:
                raise ValueError("随机抖动范围需在 0–5000ms 之间")
            if not cookies:
                raise PermissionError("尚未登录或导入 Cookie，请先完成认证")

            scheduled_dt = _parse_start_at(start_at) if mode == SelectorMode.SCHEDULED else None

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
            if not pending_items:
                raise ValueError("心愿单中没有待抢课程，请先从课程池添加或重置状态")

            self.mode = mode
            self.dispatch_order = dispatch_order
            self.sniper_strategy = sniper_strategy
            self.auto_skip_conflicts = auto_skip_conflicts
            self.prewarmed = False
            self.poll_cycles = 0
            self.interval_ms = interval_ms
            self.jitter_ms = jitter_ms
            self.start_at = scheduled_dt.isoformat() if scheduled_dt else None
            self.attempts = 0
            self.succeeded_count = 0
            self.failed_count = 0
            self.current_course = None
            self.last_error = None
            self.started_at = _now_iso()
            self.profile_key = profile.key
            self.recovered_items = 0
            self._stop_event = asyncio.Event()
            self.state = (
                SelectorState.WAITING_SCHEDULE
                if scheduled_dt
                and scheduled_dt > (datetime.now(UTC) + timedelta(milliseconds=self.time_offset_ms))
                else SelectorState.RUNNING
            )
            self.current_run_id = self._create_run_record(
                db_engine=db_engine,
                profile_key=profile.key,
                mode=mode,
                interval_ms=interval_ms,
                jitter_ms=jitter_ms,
            )

            self._task = asyncio.create_task(
                self._run_loop(
                    db_engine=db_engine,
                    profile=profile,
                    cookies=dict(cookies),
                    proxy_url=proxy_url,
                    pending_items=pending_items,
                    scheduled_dt=scheduled_dt,
                    run_id=self.current_run_id,
                )
            )
            return self.status(db_engine, profile.key)

    async def stop(
        self,
        db_engine: Engine | None = None,
        profile_key: str | None = None,
    ) -> dict[str, Any]:
        async with self._lock:
            task = self._task
            if task is not None and not task.done():
                self._stop_event.set()
                try:
                    await asyncio.wait_for(task, timeout=5.0)
                except (TimeoutError, asyncio.CancelledError):
                    task.cancel()
            self._task = None
            self.current_course = None

            counts = self._count_wishlist(db_engine, profile_key or self.profile_key)
            if self.state in (SelectorState.RUNNING, SelectorState.WAITING_SCHEDULE):
                self.state = SelectorState.PAUSED if counts["pending"] > 0 else SelectorState.IDLE
                self.event_bus.publish("selector", "info", "选课任务已安全停止")
            return self.status(db_engine, profile_key)

    async def reset(self) -> None:
        """Stop any running task and restore engine state and counters to IDLE."""
        async with self._lock:
            task = self._task
            if task is not None and not task.done():
                self._stop_event.set()
                try:
                    await asyncio.wait_for(task, timeout=5.0)
                except (TimeoutError, asyncio.CancelledError):
                    task.cancel()
            self._task = None
            self.state = SelectorState.IDLE
            self.prewarmed = False
            self.poll_cycles = 0
            self.start_at = None
            self.attempts = 0
            self.succeeded_count = 0
            self.failed_count = 0
            self.current_course = None
            self.last_error = None
            self.started_at = None
            self.profile_key = None

    async def _sleep_interruptible(self, seconds: float) -> bool:
        """Sleep up to `seconds`; returns True if stop was requested."""
        try:
            await asyncio.wait_for(self._stop_event.wait(), timeout=max(0.0, seconds))
            return True
        except TimeoutError:
            return False

    async def _process_submission(
        self,
        session: Any,
        db_engine: Engine,
        profile: EndpointProfile,
        cookies: dict[str, str],
        queue: deque[dict[str, Any]],
        entry: dict[str, Any],
        error_counts: dict[int, int],
    ) -> tuple[bool, float]:
        """Submit one course entry and update queue/state. Returns (should_abort, backoff_mult)."""
        item_id = int(entry["id"])
        cid = str(entry["course_id"])
        cname = str(entry["course_name"])
        pid = str(entry["election_profile_id"])
        self.current_course = f"{cname} ({cid})"
        self._update_item(db_engine, item_id, "running", "正在提交选课请求...")

        outcome, message = await self.eams_client.submit_course(
            session=session,
            jw_base_url=profile.jw_base_url,
            cookies=cookies,
            profile_id=pid,
            course_id=cid,
        )
        self.attempts += 1

        if outcome in (SelectionOutcome.SUCCESS, SelectionOutcome.ALREADY_SELECTED):
            self.succeeded_count += 1
            self._update_item(db_engine, item_id, "success", message)
            self.event_bus.publish(
                "selector",
                "success",
                f"[{cid}] {cname} → {message}",
                data={
                    "action": "course_selected",
                    "course_id": cid,
                    "course_name": cname,
                },
            )
            self._prune_after_success(db_engine, queue, entry)
            self._spawn_webhook(
                db_engine,
                "SUEP Online 选课成功",
                f"已抢到课程：《{cname}》（{cid}）\n结果：{message}",
            )
            return False, 1.0

        if outcome == SelectionOutcome.COOKIE_EXPIRED:
            self._update_item(db_engine, item_id, "pending", "Cookie 过期，已暂停")
            self.state = SelectorState.COOKIE_EXPIRED
            self.last_error = message
            self.event_bus.publish(
                "selector",
                "warn",
                f"检测到 Cookie 过期，引擎已自动暂停并保留剩余 {len(queue) + 1} 门课程",
                data={"action": "cookie_expired"},
            )
            self._spawn_webhook(
                db_engine,
                "SUEP Online Cookie 已过期",
                f"选课引擎已自动暂停并保留剩余 {len(queue) + 1} 门课程，请尽快重新认证。",
            )
            return True, 1.0

        if outcome == SelectionOutcome.CONFLICT:
            self.failed_count += 1
            self._update_item(db_engine, item_id, "failed", message)
            self.event_bus.publish("selector", "warn", f"[{cid}] {cname} → {message}")
            return False, 1.0

        if outcome == SelectionOutcome.FAILED:
            if self.mode == SelectorMode.SNIPER:
                self._update_item(db_engine, item_id, "pending", message)
                queue.append(entry)
                self.event_bus.publish(
                    "selector",
                    "info",
                    f"[{cid}] {cname} → {message}（捡漏模式将继续轮询）",
                )
            else:
                self.failed_count += 1
                self._update_item(db_engine, item_id, "failed", message)
                self.event_bus.publish("selector", "warn", f"[{cid}] {cname} → {message}")
            return False, 1.0

        if outcome == SelectionOutcome.NOT_OPEN:
            self._update_item(db_engine, item_id, "pending", message)
            _requeue_near_front(queue, entry)
            self.event_bus.publish(
                "selector",
                "warn",
                f"[{cid}] {cname} → {message}，等待选课开放后重试",
            )
            return False, 1.0

        if outcome == SelectionOutcome.RATE_LIMITED:
            self._update_item(db_engine, item_id, "pending", f"触发限流退避：{message}")
            _requeue_near_front(queue, entry)
            self.event_bus.publish(
                "selector",
                "warn",
                f"[{cid}] {cname} → {message}（已插回队列第2位并触发指数退避）",
            )
            return False, 2.0

        error_counts[item_id] += 1
        if (
            self.mode == SelectorMode.SCHEDULED
            and error_counts[item_id] >= MAX_SCHEDULED_ERRORS
        ):
            self.failed_count += 1
            self._update_item(db_engine, item_id, "failed", message)
            self.event_bus.publish(
                "selector",
                "error",
                f"[{cid}] {cname} → 连续异常已达上限：{message}",
            )
        else:
            self._update_item(db_engine, item_id, "pending", message)
            _requeue_near_front(queue, entry)
            self.event_bus.publish(
                "selector",
                "error",
                f"[{cid}] {cname} → {message}（已插回队前重试）",
            )
        return False, 1.0

    async def _run_loop(
        self,
        db_engine: Engine,
        profile: EndpointProfile,
        cookies: dict[str, str],
        proxy_url: str | None,
        pending_items: list[WishlistItem],
        scheduled_dt: datetime | None,
        run_id: int | None = None,
    ) -> None:
        # Phase A: coarse wait until pre-warm window (15s before scheduled start)
        if scheduled_dt is not None:
            while not self._stop_event.is_set():
                server_now = datetime.now(UTC) + timedelta(milliseconds=self.time_offset_ms)
                remaining = (scheduled_dt - server_now).total_seconds()
                if remaining <= PREWARM_LEAD_SECONDS:
                    break
                sleep_for = min(remaining - PREWARM_LEAD_SECONDS, 10.0)
                self.event_bus.publish(
                    "selector",
                    "info",
                    f"定时开抢等待中，距离预热还有 {int(max(0, remaining - PREWARM_LEAD_SECONDS))} 秒"
                    f"（距开抢 {int(remaining)} 秒）...",
                )
                if await self._sleep_interruptible(sleep_for):
                    self.state = SelectorState.PAUSED
                    self._finalize_run_record(db_engine, run_id)
                    return

        queue = build_dispatch_queue(pending_items, self.dispatch_order)
        unique_pids = list(dict.fromkeys(item.election_profile_id for item in pending_items))
        backoff = 1.0
        error_counts: dict[int, int] = defaultdict(int)

        try:
            async with create_aiohttp_session(proxy_url=proxy_url, timeout_sec=8.0) as session:
                # Phase B: Activate / pre-warm profile contexts on Keep-Alive session
                ok, code, msg = await self.eams_client.activate_profiles(
                    session, profile.jw_base_url, cookies, unique_pids
                )
                if not ok:
                    self.last_error = msg
                    if code == "COOKIE_EXPIRED":
                        self.state = SelectorState.COOKIE_EXPIRED
                        self.event_bus.publish(
                            "selector",
                            "warn",
                            msg,
                            data={"action": "cookie_expired"},
                        )
                    else:
                        self.state = SelectorState.ERROR
                        self.event_bus.publish("selector", "error", msg)
                    return

                if scheduled_dt is not None:
                    self.prewarmed = True
                    self.event_bus.publish(
                        "selector",
                        "success",
                        f"已提前预热激活 {len(unique_pids)} 个选课轮次上下文（Keep-Alive 就绪）",
                    )
                    # Phase C: precision wait until exact scheduled start time
                    while not self._stop_event.is_set():
                        server_now = datetime.now(UTC) + timedelta(milliseconds=self.time_offset_ms)
                        remaining = (scheduled_dt - server_now).total_seconds()
                        if remaining <= 0:
                            break
                        if await self._sleep_interruptible(remaining):
                            self.state = SelectorState.PAUSED
                            self._finalize_run_record(db_engine, run_id)
                            return
                else:
                    self.event_bus.publish(
                        "selector",
                        "success",
                        f"已激活 {len(unique_pids)} 个选课轮次上下文：{', '.join(unique_pids)}",
                    )

                self.state = SelectorState.RUNNING
                order_label = (
                    "严格优先级" if self.dispatch_order == DispatchOrder.STRICT else "跨轮次交错"
                )
                if self.mode == SelectorMode.SCHEDULED:
                    mode_text = f"定时开抢·{order_label}"
                elif self.sniper_strategy == SniperStrategy.MONITOR:
                    mode_text = f"余量监听捡漏·{order_label}"
                else:
                    mode_text = f"直接轮询捡漏·{order_label}"
                self.event_bus.publish(
                    "selector",
                    "info",
                    f"选课引擎已启动（{mode_text}，间隔 ≥{self.interval_ms}ms + 抖动 0-{self.jitter_ms}ms，"
                    f"共 {len(pending_items)} 门待抢课程）",
                )

                # Main Execution Loop
                if (
                    self.mode == SelectorMode.SNIPER
                    and self.sniper_strategy == SniperStrategy.MONITOR
                ):
                    while queue and not self._stop_event.is_set():
                        try:
                            counts = await self.eams_client.fetch_enrollment_counts(
                                jw_base_url=profile.jw_base_url,
                                cookies=cookies,
                                proxy_url=proxy_url,
                            )
                            self.poll_cycles += 1
                            backoff = 1.0
                        except PermissionError as exc:
                            self.state = SelectorState.COOKIE_EXPIRED
                            self.last_error = str(exc)
                            self.event_bus.publish(
                                "selector",
                                "warn",
                                f"余量监听检测到会话失效：{exc}",
                                data={"action": "cookie_expired"},
                            )
                            return
                        except (RuntimeError, ValueError, TypeError) as exc:
                            backoff = min(backoff * 2.0, MAX_BACKOFF_MULTIPLIER)
                            self.event_bus.publish(
                                "selector",
                                "warn",
                                f"余量监听异常（已退避 {backoff:.1f}x）：{exc}",
                            )
                            if await self._sleep_interruptible(
                                min((self.interval_ms / 1000.0) * backoff, 15.0)
                            ):
                                self._update_pending_after_stop(db_engine, queue)
                                break
                            continue

                        candidates: list[dict[str, Any]] = []
                        any_matched = False
                        for entry in list(queue):
                            cinfo = counts.get(str(entry["course_id"]))
                            if cinfo is None:
                                continue
                            any_matched = True
                            if int(cinfo["sc"]) < int(cinfo["lc"]):
                                candidates.append(entry)

                        # Fallback: if queryStdCount didn't cover any queued course ID,
                        # submit the top entry so monitor mode never silently deadlocks.
                        if not any_matched and queue:
                            candidates = [queue[0]]

                        if candidates:
                            submitted_any = False
                            for entry in candidates:
                                if self._stop_event.is_set():
                                    break
                                if entry not in queue:
                                    # Already pruned by a backup/conflict peer in this burst.
                                    continue
                                if submitted_any:
                                    base_ms = self.interval_ms + random.uniform(0, self.jitter_ms)
                                    pace_sec = min((base_ms / 1000.0) * backoff, 15.0)
                                    if await self._sleep_interruptible(pace_sec):
                                        self._update_pending_after_stop(db_engine, queue)
                                        break
                                queue.remove(entry)
                                abort, mult = await self._process_submission(
                                    session=session,
                                    db_engine=db_engine,
                                    profile=profile,
                                    cookies=cookies,
                                    queue=queue,
                                    entry=entry,
                                    error_counts=error_counts,
                                )
                                submitted_any = True
                                backoff = (
                                    min(backoff * mult, MAX_BACKOFF_MULTIPLIER)
                                    if mult > 1.0
                                    else 1.0
                                )
                                if abort:
                                    return
                        else:
                            if self.poll_cycles == 1 or self.poll_cycles % 10 == 0:
                                self.event_bus.publish(
                                    "selector",
                                    "info",
                                    f"余量监听第 {self.poll_cycles} 轮：待抢 {len(queue)} 门暂满，继续蹲守...",
                                )

                        if queue and not self._stop_event.is_set():
                            base_ms = self.interval_ms + random.uniform(0, self.jitter_ms)
                            delay_sec = min((base_ms / 1000.0) * backoff, 15.0)
                            if await self._sleep_interruptible(delay_sec):
                                self._update_pending_after_stop(db_engine, queue)
                                break
                else:
                    while queue and not self._stop_event.is_set():
                        entry = queue.popleft()
                        abort, mult = await self._process_submission(
                            session=session,
                            db_engine=db_engine,
                            profile=profile,
                            cookies=cookies,
                            queue=queue,
                            entry=entry,
                            error_counts=error_counts,
                        )
                        backoff = (
                            min(backoff * mult, MAX_BACKOFF_MULTIPLIER) if mult > 1.0 else 1.0
                        )
                        if abort:
                            return

                        if queue and not self._stop_event.is_set():
                            base_ms = self.interval_ms + random.uniform(0, self.jitter_ms)
                            delay_sec = min((base_ms / 1000.0) * backoff, 15.0)
                            if await self._sleep_interruptible(delay_sec):
                                self._update_pending_after_stop(db_engine, queue)
                                break

            if self._stop_event.is_set():
                self.state = SelectorState.PAUSED if queue else SelectorState.IDLE
            elif not queue:
                self.state = (
                    SelectorState.SUCCESS if self.succeeded_count > 0 else SelectorState.IDLE
                )
                self.event_bus.publish(
                    "selector",
                    "success" if self.succeeded_count > 0 else "info",
                    f"选课队列执行完毕：成功 {self.succeeded_count}，失败 {self.failed_count}，"
                    f"总请求 {self.attempts} 次",
                )
        finally:
            self.current_course = None
            self._finalize_run_record(db_engine, run_id)

    def _update_pending_after_stop(
        self,
        db_engine: Engine,
        queue: deque[dict[str, Any]],
    ) -> None:
        for entry in queue:
            self._update_item(db_engine, int(entry["id"]), "pending", "已暂停")
