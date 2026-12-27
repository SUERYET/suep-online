import { useCallback, useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  ArrowDown,
  ArrowUp,
  Bell,
  BellOff,
  CalendarRange,
  CheckCircle2,
  ChevronDown,
  ChevronUp,
  ChevronsUp,
  Clock,
  FlaskConical,
  KeyRound,
  Layers,
  Loader2,
  Play,
  Plus,
  Radar,
  RefreshCw,
  RotateCcw,
  Search,
  ShieldCheck,
  Square,
  Trash2,
  Zap,
} from "lucide-react";
import LogTerminal from "@/components/LogTerminal";
import MiniScheduleGrid from "@/components/MiniScheduleGrid";
import {
  activateProfile,
  addWishlistItem,
  clearWishlist,
  deleteWishlistItem,
  discoverElectionProfiles,
  fetchCourses,
  fetchMockState,
  fetchSelectorRuns,
  fetchSelectorStatus,
  fetchWishlist,
  mockQuickLogin,
  refreshCourseCounts,
  releaseMockSeat,
  reorderWishlist,
  resetMockState,
  resetWishlistStatus,
  runSelectorPreflight,
  startSelector,
  stopSelector,
  syncCourses,
  syncServerTime,
  updateMockConfig,
  updateWishlistItem,
  type AuthStatus,
  type CourseItem,
  type DiscoveredProfile,
  type DispatchOrder,
  type EndpointProfile,
  type EventRecord,
  type MockState,
  type PreflightResult,
  type SelectionRun,
  type SelectorMode,
  type SelectorStatus,
  type ServerTimeResult,
  type SniperStrategy,
  type WishlistItem,
} from "@/services/api";
import { requestNotifyPermission } from "@/utils/notify";

interface CourseSelectorPageProps {
  profiles: EndpointProfile[];
  activeProfile: EndpointProfile | null;
  authStatus: AuthStatus | null;
  events: EventRecord[];
  sseConnected: boolean;
  notifyEnabled: boolean;
  soundEnabled: boolean;
  onNotifyEnabledChange: (enabled: boolean) => void;
  onSoundEnabledChange: (enabled: boolean) => void;
  onAuthStatusChange: (status: AuthStatus) => void;
  onProfilesChanged: () => Promise<void>;
  onGoToDashboard: () => void;
  onClearEvents: () => void;
}

const STATE_META: Record<
  SelectorStatus["state"],
  { label: string; className: string }
> = {
  idle: {
    label: "空闲",
    className:
      "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300",
  },
  waiting_schedule: {
    label: "等待开抢",
    className:
      "border-sky-200 bg-sky-50 text-sky-700 dark:border-sky-900 dark:bg-sky-950/60 dark:text-sky-300",
  },
  running: {
    label: "运行中",
    className:
      "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300",
  },
  paused: {
    label: "已暂停",
    className:
      "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/50 dark:text-amber-300",
  },
  success: {
    label: "全部完成",
    className:
      "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300",
  },
  cookie_expired: {
    label: "Cookie 已过期",
    className:
      "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300",
  },
  error: {
    label: "异常",
    className:
      "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300",
  },
};

const ITEM_STATUS_META: Record<
  WishlistItem["status"],
  { label: string; className: string }
> = {
  pending: {
    label: "待抢",
    className: "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-300",
  },
  running: {
    label: "提交中",
    className: "bg-blue-100 text-blue-700 dark:bg-blue-950 dark:text-blue-300",
  },
  success: {
    label: "已选上",
    className: "bg-emerald-100 text-emerald-700 dark:bg-emerald-950 dark:text-emerald-300",
  },
  failed: {
    label: "失败",
    className: "bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300",
  },
  skipped: {
    label: "已跳过",
    className: "bg-slate-200/80 text-slate-500 dark:bg-slate-800/80 dark:text-slate-400",
  },
};

const GROUP_PRESETS = ["体育备选", "通识备选", "专业课备选"];

const INPUT_CLASS =
  "rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 outline-none transition focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900";

function computeDispatchPreview(
  wishlist: WishlistItem[],
  dispatchOrder: DispatchOrder,
): WishlistItem[] {
  const pending = wishlist.filter((item) => item.status === "pending" || item.status === "running");
  if (dispatchOrder === "strict") return pending;

  const grouped = new Map<string, WishlistItem[]>();
  for (const item of pending) {
    const arr = grouped.get(item.election_profile_id) ?? [];
    arr.push(item);
    grouped.set(item.election_profile_id, arr);
  }
  const groups = Array.from(grouped.values());
  const maxLen = groups.reduce((m, g) => Math.max(m, g.length), 0);
  const out: WishlistItem[] = [];
  for (let i = 0; i < maxLen; i += 1) {
    for (const g of groups) {
      if (i < g.length) out.push(g[i]);
    }
  }
  return out;
}

export default function CourseSelectorPage({
  profiles,
  activeProfile,
  authStatus,
  events,
  sseConnected,
  notifyEnabled,
  soundEnabled,
  onNotifyEnabledChange,
  onSoundEnabledChange,
  onAuthStatusChange,
  onProfilesChanged,
  onGoToDashboard,
  onClearEvents,
}: CourseSelectorPageProps) {
  const [electionPid, setElectionPid] = useState(activeProfile?.default_profile_id || "202601");
  const [keyword, setKeyword] = useState("");
  const [courseType, setCourseType] = useState("");
  const [onlyAvailable, setOnlyAvailable] = useState(false);
  const [hideConflicts, setHideConflicts] = useState(false);
  const [showAllRounds, setShowAllRounds] = useState(false);
  const [showManualAdd, setShowManualAdd] = useState(false);
  const [manualPid, setManualPid] = useState("");
  const [manualCourseId, setManualCourseId] = useState("");
  const [manualGroup, setManualGroup] = useState("");

  const [courses, setCourses] = useState<CourseItem[]>([]);
  const [discoveredRounds, setDiscoveredRounds] = useState<DiscoveredProfile[]>([]);
  const [wishlist, setWishlist] = useState<WishlistItem[]>([]);
  const [selectorStatus, setSelectorStatus] = useState<SelectorStatus | null>(null);
  const [runs, setRuns] = useState<SelectionRun[]>([]);
  const [serverTime, setServerTime] = useState<ServerTimeResult | null>(null);
  const [preflight, setPreflight] = useState<PreflightResult | null>(null);
  const [mockState, setMockState] = useState<MockState | null>(null);
  const [showScheduleGrid, setShowScheduleGrid] = useState(true);
  const [editingGroupId, setEditingGroupId] = useState<number | null>(null);
  const [editingGroupValue, setEditingGroupValue] = useState("");

  const [mode, setMode] = useState<SelectorMode>("sniper");
  const [dispatchOrder, setDispatchOrder] = useState<DispatchOrder>("strict");
  const [sniperStrategy, setSniperStrategy] = useState<SniperStrategy>("monitor");
  const [autoSkipConflicts, setAutoSkipConflicts] = useState(false);
  const [intervalMs, setIntervalMs] = useState("1200");
  const [jitterMs, setJitterMs] = useState("300");
  const [startAt, setStartAt] = useState("");

  const [busy, setBusy] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "warn" | "err"; text: string } | null>(
    null,
  );

  const mockProfile = useMemo(() => profiles.find((p) => p.is_mock) ?? null, [profiles]);
  const isMockActive = Boolean(activeProfile?.is_mock);

  useEffect(() => {
    setDiscoveredRounds([]);
    if (activeProfile?.default_profile_id) {
      setElectionPid(activeProfile.default_profile_id);
    }
  }, [activeProfile?.key, activeProfile?.default_profile_id]);

  const loadCourses = useCallback(
    async (pidOverride?: string) => {
      try {
        const targetPid = (pidOverride ?? electionPid).trim();
        const list = await fetchCourses({
          keyword: keyword.trim() || undefined,
          course_type: courseType || undefined,
          election_profile_id: showAllRounds ? undefined : targetPid || undefined,
          only_available: onlyAvailable,
        });
        setCourses(list);
      } catch {
        // Keep previous list on transient error
      }
    },
    [keyword, courseType, onlyAvailable, showAllRounds, electionPid],
  );

  const loadSelectorData = useCallback(async () => {
    try {
      const [wl, st, runList] = await Promise.all([
        fetchWishlist(),
        fetchSelectorStatus(),
        fetchSelectorRuns(10),
      ]);
      setWishlist(wl);
      setSelectorStatus(st);
      setRuns(runList);
      if (isMockActive) {
        const ms = await fetchMockState();
        setMockState(ms);
      }
    } catch {
      // Ignore transient errors
    }
  }, [isMockActive]);

  useEffect(() => {
    void loadCourses();
  }, [loadCourses, activeProfile?.key]);

  useEffect(() => {
    void loadSelectorData();
  }, [loadSelectorData, activeProfile?.key]);

  // Refresh selector status/wishlist whenever new selector SSE events arrive.
  const selectorEventCount = useMemo(
    () => events.filter((e) => e.channel === "selector").length,
    [events],
  );
  useEffect(() => {
    if (selectorEventCount > 0) {
      void loadSelectorData();
      if (isMockActive) {
        void loadCourses();
      }
    }
  }, [selectorEventCount, loadSelectorData, loadCourses, isMockActive]);

  const courseTypes = useMemo(() => {
    const set = new Set<string>();
    for (const c of courses) {
      if (c.course_type) set.add(c.course_type);
    }
    return Array.from(set);
  }, [courses]);

  const wishlistCourseIds = useMemo(
    () => new Set(wishlist.map((item) => `${item.election_profile_id}:${item.course_id}`)),
    [wishlist],
  );

  const visibleCourses = useMemo(
    () =>
      hideConflicts
        ? courses.filter((c) => (c.wishlist_conflicts?.length ?? 0) === 0)
        : courses,
    [courses, hideConflicts],
  );

  const dispatchPreview = useMemo(
    () => computeDispatchPreview(wishlist, dispatchOrder),
    [wishlist, dispatchOrder],
  );

  const handleSwitchToMock = async () => {
    if (!mockProfile) return;
    setBusy("switch-mock");
    setFeedback(null);
    try {
      await activateProfile(mockProfile.id);
      await onProfilesChanged();
      setElectionPid("202601");
      setFeedback({ kind: "ok", text: "已切换到本地 Mock 教务通道（零风险演练环境）" });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "切换失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleMockQuickLogin = async () => {
    setBusy("mock-login");
    setFeedback(null);
    try {
      const res = await mockQuickLogin();
      onAuthStatusChange(res.status);
      setFeedback({ kind: "ok", text: "已一键导入并校验本地 Mock 会话 Cookie" });
      await loadSelectorData();
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Mock 登录失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleMockToggle = async (
    patch: Partial<
      Pick<
        MockState,
        | "selection_open"
        | "force_cookie_expired"
        | "force_rate_limit"
        | "auto_release_after_attempts"
      >
    >,
  ) => {
    try {
      const next = await updateMockConfig(patch);
      setMockState(next);
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "更新 Mock 状态失败" });
    }
  };

  const handleMockRelease = async (courseId: string) => {
    try {
      const res = await releaseMockSeat(courseId);
      setMockState(res.state);
      await loadCourses();
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "释放名额失败" });
    }
  };

  const handleMockReset = async () => {
    setBusy("mock-reset");
    try {
      const next = await resetMockState();
      setMockState(next);
      await Promise.all([loadCourses(), loadSelectorData()]);
      setFeedback({ kind: "ok", text: "已重置 Mock 教务、课程缓存、心愿单与引擎状态" });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "重置失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleDiscoverProfiles = async () => {
    setBusy("discover");
    setFeedback(null);
    try {
      const res = await discoverElectionProfiles();
      setDiscoveredRounds(res.rounds);
      if (res.rounds.length > 0) {
        setFeedback({ kind: "ok", text: `${res.message}，点击下方轮次标签即可一键同步课程池` });
      } else {
        setFeedback({ kind: "warn", text: res.message });
      }
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "扫描轮次失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleSyncCourses = async (pidOverride?: string) => {
    const pid = (pidOverride ?? electionPid).trim();
    if (!pid) {
      setFeedback({ kind: "warn", text: "请先输入选课轮次 profileId" });
      return;
    }
    setBusy("sync");
    setFeedback(null);
    try {
      const res = await syncCourses(pid);
      if (res.count === 0) {
        setFeedback({
          kind: "warn",
          text: `轮次 #${res.election_profile_id} 同步完成，但当前返回 0 门课程（可能尚未开放）`,
        });
      } else {
        setFeedback({
          kind: "ok",
          text: `已同步轮次 #${res.election_profile_id} 共 ${res.count} 门课程`,
        });
      }
      await loadCourses(res.election_profile_id);
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "同步课程失败" });
      await loadCourses(pid);
    } finally {
      setBusy(null);
    }
  };

  const handleRefreshCounts = async () => {
    setBusy("refresh-counts");
    setFeedback(null);
    try {
      const res = await refreshCourseCounts();
      setFeedback({ kind: "ok", text: `已刷新 ${res.updated} 门课程实时余量` });
      await loadCourses();
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "刷新余量失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleAddToWishlist = async (course: CourseItem) => {
    setFeedback(null);
    try {
      const created = await addWishlistItem({
        election_profile_id: course.election_profile_id,
        course_id: course.course_id,
      });
      await Promise.all([loadSelectorData(), loadCourses()]);
      if (created.conflicts.length > 0) {
        const names = created.conflicts.map((c) => c.course_name).join("、");
        setFeedback({ kind: "warn", text: `已加入心愿单，但与《${names}》存在时间冲突！` });
      }
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "加入心愿单失败" });
    }
  };

  const handleManualAdd = async () => {
    const pid = (manualPid || electionPid).trim();
    const cid = manualCourseId.trim();
    if (!pid || !cid) {
      setFeedback({ kind: "warn", text: "请填写 profileId 与 courseId" });
      return;
    }
    setBusy("manual-add");
    setFeedback(null);
    try {
      await addWishlistItem({
        election_profile_id: pid,
        course_id: cid,
        group_name: manualGroup.trim(),
      });
      setManualCourseId("");
      setManualGroup("");
      await Promise.all([loadSelectorData(), loadCourses()]);
      setFeedback({ kind: "ok", text: `已手动加入课程 #${pid}/${cid}` });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "手动加入失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleSaveGroup = async (itemId: number, groupName: string) => {
    setFeedback(null);
    try {
      const next = await updateWishlistItem(itemId, { group_name: groupName.trim() });
      setWishlist(next);
      setEditingGroupId(null);
      setEditingGroupValue("");
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "更新备选组失败" });
    }
  };

  const handleMoveWishlist = async (index: number, direction: -1 | 1) => {
    const targetIndex = index + direction;
    if (targetIndex < 0 || targetIndex >= wishlist.length) return;
    const ids = wishlist.map((item) => item.id);
    const [moved] = ids.splice(index, 1);
    ids.splice(targetIndex, 0, moved);
    const next = await reorderWishlist(ids);
    setWishlist(next);
  };

  const handlePinWishlistTop = async (index: number) => {
    if (index <= 0) return;
    const ids = wishlist.map((item) => item.id);
    const [moved] = ids.splice(index, 1);
    ids.unshift(moved);
    const next = await reorderWishlist(ids);
    setWishlist(next);
  };

  const handleDeleteWishlist = async (id: number) => {
    await deleteWishlistItem(id);
    await Promise.all([loadSelectorData(), loadCourses()]);
  };

  const handleResetWishlistStatus = async () => {
    const next = await resetWishlistStatus();
    setWishlist(next);
    await loadCourses();
    setFeedback({ kind: "ok", text: "已将心愿单全部课程重置为「待抢」" });
  };

  const handleClearWishlist = async () => {
    if (!window.confirm("确定清空当前通道的全部心愿单课程吗？")) return;
    setBusy("clear-wishlist");
    setFeedback(null);
    try {
      const res = await clearWishlist();
      await Promise.all([loadSelectorData(), loadCourses()]);
      setFeedback({ kind: "ok", text: `已清空心愿单（共 ${res.deleted_count} 门）` });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "清空心愿单失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleToggleNotify = async () => {
    if (notifyEnabled) {
      onNotifyEnabledChange(false);
      return;
    }
    const granted = await requestNotifyPermission();
    onNotifyEnabledChange(granted);
    if (!granted) {
      setFeedback({ kind: "warn", text: "浏览器未授予通知权限，将仅使用提示音提醒" });
    }
  };

  const handleStartEngine = async () => {
    setBusy("start");
    setFeedback(null);
    const interval = Number(intervalMs);
    if (Number.isNaN(interval) || interval < 1000) {
      setFeedback({ kind: "warn", text: "安全下限要求请求间隔 ≥ 1000ms" });
      setBusy(null);
      return;
    }
    try {
      const next = await startSelector({
        mode,
        interval_ms: interval,
        jitter_ms: Math.max(0, Number(jitterMs) || 0),
        start_at: mode === "scheduled" && startAt ? startAt : null,
        dispatch_order: dispatchOrder,
        sniper_strategy: sniperStrategy,
        auto_skip_conflicts: autoSkipConflicts,
      });
      setSelectorStatus(next);
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "启动选课引擎失败" });
    } finally {
      setBusy(null);
    }
  };

  const handlePreflight = async () => {
    setBusy("preflight");
    setFeedback(null);
    try {
      const res = await runSelectorPreflight();
      setPreflight(res);
      if (res.server_time?.ok) {
        setServerTime(res.server_time);
      }
      await loadCourses();
      setFeedback({
        kind: res.ok ? "ok" : "warn",
        text: res.ok
          ? `战前体检通过：待抢 ${res.summary.total_pending} 门（有余量 ${res.summary.available_count} / 已满 ${res.summary.full_count}）`
          : `战前体检发现问题：${!res.auth.valid ? res.auth.message : res.activation.message}`,
      });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "战前体检失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleSyncServerTime = async () => {
    setBusy("sync-time");
    setFeedback(null);
    try {
      const res = await syncServerTime();
      setServerTime(res);
      if (res.ok) {
        setFeedback({
          kind: "ok",
          text: `已校准服务器时间：偏差 ${res.offset_ms >= 0 ? "+" : ""}${res.offset_ms}ms（RTT ${res.rtt_ms ?? "-"}ms）`,
        });
      } else {
        setFeedback({ kind: "warn", text: `时间校准失败：${res.error ?? "未知原因"}` });
      }
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "时间校准失败" });
    } finally {
      setBusy(null);
    }
  };

  const handleStopEngine = async () => {
    setBusy("stop");
    try {
      const next = await stopSelector();
      setSelectorStatus(next);
    } finally {
      setBusy(null);
    }
  };

  const stateMeta = STATE_META[selectorStatus?.state ?? "idle"];
  const fullMockCourses = mockState?.courses.filter((c) => c.std_count >= c.limit_count) ?? [];

  return (
    <div className="space-y-5">
      {/* Top Mock Drill Bar */}
      {!isMockActive ? (
        <section className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50/70 px-4 py-3 text-xs text-amber-900 dark:border-amber-900/70 dark:bg-amber-950/30 dark:text-amber-200">
          <div className="flex items-center gap-2">
            <FlaskConical className="h-4 w-4 shrink-0" />
            <span>
              当前为 <strong>{activeProfile?.name ?? "默认通道"}</strong>。建议开发调试时先使用本地
              Mock 教务演练，零风险验证选课与冲突检测流程。
            </span>
          </div>
          {mockProfile && (
            <button
              type="button"
              onClick={() => void handleSwitchToMock()}
              disabled={busy === "switch-mock"}
              className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white transition hover:bg-amber-700 disabled:opacity-60"
            >
              {busy === "switch-mock" && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              切换到本地 Mock 演练
            </button>
          )}
        </section>
      ) : (
        <section className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-4 dark:border-indigo-900/70 dark:bg-indigo-950/25">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2 text-indigo-900 dark:text-indigo-200">
              <FlaskConical className="h-4.5 w-4.5" />
              <span className="text-sm font-semibold">本地 Mock 教务演练台（零风险）</span>
              <span className="rounded bg-indigo-600/15 px-1.5 py-0.5 font-mono text-[10px] font-medium text-indigo-700 dark:text-indigo-300">
                非标准 JSON 仿真
              </span>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleMockQuickLogin()}
                disabled={busy === "mock-login"}
                className="inline-flex items-center gap-1 rounded-lg bg-indigo-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                <KeyRound className="h-3.5 w-3.5" />
                {authStatus?.valid ? "刷新 Mock Cookie" : "一键 Mock 登录"}
              </button>
              <button
                type="button"
                onClick={() => void handleMockReset()}
                disabled={busy === "mock-reset"}
                className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-white px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300 dark:hover:bg-indigo-950"
              >
                <RotateCcw className="h-3.5 w-3.5" />
                重置模拟数据
              </button>
            </div>
          </div>

          {mockState && (
            <div className="mt-3 flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-slate-700 dark:text-slate-300">
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={mockState.selection_open}
                  onChange={(e) => void handleMockToggle({ selection_open: e.target.checked })}
                  className="rounded border-slate-300"
                />
                选课开放
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={mockState.force_rate_limit}
                  onChange={(e) => void handleMockToggle({ force_rate_limit: e.target.checked })}
                  className="rounded border-slate-300"
                />
                模拟限流（过快）
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5">
                <input
                  type="checkbox"
                  checked={mockState.force_cookie_expired}
                  onChange={(e) =>
                    void handleMockToggle({ force_cookie_expired: e.target.checked })
                  }
                  className="rounded border-slate-300"
                />
                模拟 Cookie 过期（302）
              </label>
              <label className="inline-flex items-center gap-1.5">
                <span>自动放名额：第</span>
                <input
                  type="number"
                  min={0}
                  max={20}
                  value={mockState.auto_release_after_attempts}
                  onChange={(e) =>
                    void handleMockToggle({
                      auto_release_after_attempts: Math.max(0, Number(e.target.value) || 0),
                    })
                  }
                  className="w-12 rounded-md border border-slate-200 bg-white px-1.5 py-0.5 text-center font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
                />
                <span>次尝试（0=关闭）</span>
              </label>
            </div>
          )}

          {fullMockCourses.length > 0 && (
            <div className="mt-2.5 flex flex-wrap items-center gap-1.5 text-[11px]">
              <span className="text-slate-500 dark:text-slate-400">手动放出退课名额：</span>
              {fullMockCourses.map((c) => (
                <button
                  key={c.course_id}
                  type="button"
                  onClick={() => void handleMockRelease(c.course_id)}
                  className="rounded-md border border-indigo-200 bg-white px-2 py-0.5 text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300 dark:hover:bg-indigo-900/50"
                >
                  +1 {c.name}
                </button>
              ))}
            </div>
          )}
        </section>
      )}

      {/* Resume / Recovery Banner */}
      {(selectorStatus?.recovered_items ?? 0) > 0 && selectorStatus?.state !== "running" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-amber-200 bg-amber-50 px-4 py-3 text-xs text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200">
          <div className="flex items-center gap-2">
            <RotateCcw className="h-4 w-4 shrink-0" />
            <span>
              已从 SQLite 断点恢复 <strong>{selectorStatus?.recovered_items}</strong> 门上次未完成的待抢课程，确认会话有效后可直接继续启动。
            </span>
          </div>
        </div>
      )}

      {/* Cookie Expired Alert */}
      {selectorStatus?.state === "cookie_expired" && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-800 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-200">
          <div className="flex items-center gap-2">
            <AlertTriangle className="h-4 w-4 shrink-0" />
            <span>检测到教务 Cookie 已过期，选课引擎已自动暂停并保留剩余队列！</span>
          </div>
          <button
            type="button"
            onClick={onGoToDashboard}
            className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700"
          >
            前往重新认证
          </button>
        </div>
      )}

      {feedback && (
        <div
          className={`rounded-xl border px-3.5 py-2.5 text-xs ${
            feedback.kind === "ok"
              ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-300"
              : feedback.kind === "warn"
                ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300"
                : "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300"
          }`}
        >
          {feedback.text}
        </div>
      )}

      {/* Main Two-Column Grid */}
      <div className="grid gap-5 xl:grid-cols-5">
        {/* Left 3 cols: Course Pool + Wishlist */}
        <div className="space-y-5 xl:col-span-3">
          {/* Course Pool */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">课程池检索（本地 SQLite 缓存）</h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  {showAllRounds ? "全部轮次" : `当前轮次 #${electionPid || "-"}`} · 共 {visibleCourses.length} 门匹配课程
                  {hideConflicts && visibleCourses.length < courses.length
                    ? `（已隐藏 ${courses.length - visibleCourses.length} 门冲突）`
                    : ""}
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {isMockActive && (
                  <div className="flex gap-1">
                    {["202601", "202602"].map((pid) => (
                      <button
                        key={pid}
                        type="button"
                        onClick={() => {
                          setElectionPid(pid);
                          void handleSyncCourses(pid);
                        }}
                        className={`rounded-lg border px-2 py-1 font-mono text-[11px] transition ${
                          electionPid === pid
                            ? "border-blue-300 bg-blue-50 text-blue-700 dark:border-blue-800 dark:bg-blue-950/60 dark:text-blue-300"
                            : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                        }`}
                      >
                        {pid}
                      </button>
                    ))}
                  </div>
                )}
                <input
                  type="text"
                  value={electionPid}
                  onChange={(e) => setElectionPid(e.target.value)}
                  placeholder="profileId"
                  className={`${INPUT_CLASS} w-24 font-mono`}
                />
                <button
                  type="button"
                  onClick={() => void handleDiscoverProfiles()}
                  disabled={busy === "discover"}
                  className="inline-flex items-center gap-1 rounded-xl border border-indigo-200 bg-indigo-50 px-2.5 py-1.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-900/60"
                >
                  {busy === "discover" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Radar className="h-3.5 w-3.5" />
                  )}
                  自动发现轮次
                </button>
                <button
                  type="button"
                  onClick={() => void handleSyncCourses()}
                  disabled={busy === "sync"}
                  className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
                >
                  {busy === "sync" ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <RefreshCw className="h-3.5 w-3.5" />
                  )}
                  同步课程
                </button>
                <button
                  type="button"
                  onClick={() => void handleRefreshCounts()}
                  disabled={busy === "refresh-counts"}
                  className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                >
                  刷新余量
                </button>
              </div>
            </div>

            {discoveredRounds.length > 0 && (
              <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-xl border border-indigo-200/70 bg-indigo-50/40 p-2.5 dark:border-indigo-900/60 dark:bg-indigo-950/20">
                <span className="text-[11px] font-medium text-indigo-700 dark:text-indigo-300">
                  已发现开放轮次：
                </span>
                {discoveredRounds.map((round) => (
                  <button
                    key={round.profile_id}
                    type="button"
                    onClick={() => {
                      setElectionPid(round.profile_id);
                      void handleSyncCourses(round.profile_id);
                    }}
                    className={`rounded-lg border px-2.5 py-1 text-left text-[11px] transition ${
                      electionPid === round.profile_id
                        ? "border-indigo-400 bg-indigo-100 text-indigo-800 dark:border-indigo-600 dark:bg-indigo-900/60 dark:text-indigo-200"
                        : "border-indigo-200 bg-white text-slate-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-indigo-950/60"
                    }`}
                    title={round.time_range || undefined}
                  >
                    <span className="font-medium">{round.name}</span>
                    {round.category && !round.name.includes(round.category) && (
                      <span className="ml-1.5 rounded bg-indigo-600/15 px-1 py-0 text-[10px] font-medium text-indigo-700 dark:text-indigo-300">
                        {round.category}
                      </span>
                    )}
                    <span className="ml-1.5 font-mono text-[10px] opacity-75">
                      #{round.profile_id}
                    </span>
                    {round.time_range && (
                      <span className="ml-1.5 text-[10px] opacity-65">
                        ({round.time_range})
                      </span>
                    )}
                  </button>
                ))}
              </div>
            )}

            <div className="mt-3 flex flex-wrap items-center gap-2">
              <div className="relative min-w-[180px] flex-1">
                <Search className="pointer-events-none absolute top-1/2 left-2.5 h-3.5 w-3.5 -translate-y-1/2 text-slate-400" />
                <input
                  type="text"
                  value={keyword}
                  onChange={(e) => setKeyword(e.target.value)}
                  placeholder="搜索课程名、教师、课号或 ID"
                  className={`${INPUT_CLASS} w-full pl-8`}
                />
              </div>
              <select
                value={courseType}
                onChange={(e) => setCourseType(e.target.value)}
                className={INPUT_CLASS}
              >
                <option value="" className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
                  全部类型
                </option>
                {courseTypes.map((t) => (
                  <option
                    key={t}
                    value={t}
                    className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100"
                  >
                    {t}
                  </option>
                ))}
              </select>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600 dark:text-slate-400">
                <input
                  type="checkbox"
                  checked={onlyAvailable}
                  onChange={(e) => setOnlyAvailable(e.target.checked)}
                  className="rounded border-slate-300 dark:border-slate-600 dark:bg-slate-900"
                />
                仅看有余量
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600 dark:text-slate-400">
                <input
                  type="checkbox"
                  checked={hideConflicts}
                  onChange={(e) => setHideConflicts(e.target.checked)}
                  className="rounded border-slate-300 dark:border-slate-600 dark:bg-slate-900"
                />
                隐藏冲突
              </label>
              <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600 dark:text-slate-400">
                <input
                  type="checkbox"
                  checked={showAllRounds}
                  onChange={(e) => setShowAllRounds(e.target.checked)}
                  className="rounded border-slate-300 dark:border-slate-600 dark:bg-slate-900"
                />
                全部轮次
              </label>
              <button
                type="button"
                onClick={() => setShowManualAdd((prev) => !prev)}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
              >
                <Plus className="h-3 w-3" />
                按 ID 加入
              </button>
            </div>

            {showManualAdd && (
              <div className="mt-2.5 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/40">
                <input
                  type="text"
                  value={manualPid}
                  onChange={(e) => setManualPid(e.target.value)}
                  placeholder={`profileId (默认 ${electionPid || "必填"})`}
                  className={`${INPUT_CLASS} w-36 font-mono`}
                />
                <input
                  type="text"
                  value={manualCourseId}
                  onChange={(e) => setManualCourseId(e.target.value)}
                  placeholder="courseId（必填）"
                  className={`${INPUT_CLASS} w-32 font-mono`}
                />
                <input
                  type="text"
                  value={manualGroup}
                  onChange={(e) => setManualGroup(e.target.value)}
                  placeholder="备选组名（选填）"
                  className={`${INPUT_CLASS} w-32`}
                />
                <button
                  type="button"
                  onClick={() => void handleManualAdd()}
                  disabled={busy === "manual-add"}
                  className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 dark:hover:bg-blue-500"
                >
                  加入队列
                </button>
              </div>
            )}

            <div className="mt-3 max-h-72 overflow-y-auto rounded-xl border border-slate-200/80 dark:border-slate-800">
              {visibleCourses.length === 0 ? (
                <div className="px-4 py-8 text-center text-xs text-slate-500 dark:text-slate-400">
                  {courses.length === 0
                    ? "暂无课程缓存。请先确认会话有效并点击「同步课程」。"
                    : "筛选条件下暂无课程（可取消「隐藏冲突」或「仅看有余量」）。"}
                </div>
              ) : (
                <ul className="divide-y divide-slate-200/70 dark:divide-slate-800">
                  {visibleCourses.map((course) => {
                    const key = `${course.election_profile_id}:${course.course_id}`;
                    const added = wishlistCourseIds.has(key);
                    const full = course.remaining !== null && course.remaining <= 0;
                    const wlConflicts = course.wishlist_conflicts ?? [];
                    return (
                      <li
                        key={course.id}
                        className={`flex flex-wrap items-center justify-between gap-3 px-3.5 py-2.5 text-xs hover:bg-slate-50 dark:hover:bg-slate-800/40 ${
                          wlConflicts.length > 0 && !added ? "bg-amber-50/30 dark:bg-amber-950/10" : ""
                        }`}
                      >
                        <div className="min-w-0 flex-1 space-y-0.5">
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="font-semibold text-slate-900 dark:text-slate-100">
                              {course.name}
                            </span>
                            <span className="font-mono text-[10px] text-slate-400">
                              {course.course_id}
                            </span>
                            <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                              {course.course_type || "课程"} · {course.credits}学分
                            </span>
                          </div>
                          <div className="text-[11px] text-slate-500 dark:text-slate-400">
                            {course.teacher || "教师待定"} · {course.schedule_text}
                          </div>
                          {wlConflicts.length > 0 && !added && (
                            <div className="flex items-center gap-1 text-[10px] font-medium text-amber-700 dark:text-amber-300">
                              <AlertTriangle className="h-3 w-3 shrink-0" />
                              与心愿单冲突：{wlConflicts.map((c) => `《${c.course_name}》`).join("、")}
                            </div>
                          )}
                        </div>

                        <div className="flex items-center gap-2">
                          <span
                            className={`rounded-md px-2 py-0.5 font-mono text-[11px] font-medium ${
                              full
                                ? "bg-rose-50 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                                : "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300"
                            }`}
                          >
                            {course.std_count ?? "?"}/{course.limit_count ?? "?"}
                            {full ? " 满员" : ` 余${course.remaining}`}
                          </span>
                          <button
                            type="button"
                            disabled={added}
                            onClick={() => void handleAddToWishlist(course)}
                            className="inline-flex items-center gap-1 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-[11px] font-medium text-blue-700 transition hover:bg-blue-100 disabled:border-slate-200 disabled:bg-slate-100 disabled:text-slate-400 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300 dark:hover:bg-blue-900/60 dark:disabled:border-slate-800 dark:disabled:bg-slate-800"
                          >
                            {added ? (
                              <>
                                <CheckCircle2 className="h-3 w-3" />
                                已加入
                              </>
                            ) : (
                              <>
                                <Plus className="h-3 w-3" />
                                加入
                              </>
                            )}
                          </button>
                        </div>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </section>

          {/* Wishlist Queue */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div>
                <h2 className="text-sm font-semibold">抢课心愿单队列（支持互斥备选组与置顶）</h2>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  同备选组内高优先级选上后自动跳过其余备选；自动检测时间冲突
                </p>
              </div>
              <div className="flex flex-wrap items-center gap-2">
                {wishlist.length > 0 && (
                  <button
                    type="button"
                    onClick={() => setShowScheduleGrid((prev) => !prev)}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    <CalendarRange className="h-3 w-3" />
                    {showScheduleGrid ? "隐藏周课表" : "显示周课表"}
                    {showScheduleGrid ? (
                      <ChevronUp className="h-3 w-3" />
                    ) : (
                      <ChevronDown className="h-3 w-3" />
                    )}
                  </button>
                )}
                {wishlist.length > 0 && (
                  <button
                    type="button"
                    onClick={() => void handleResetWishlistStatus()}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    <RotateCcw className="h-3 w-3" />
                    全部重置为待抢
                  </button>
                )}
                {wishlist.length > 0 && (
                  <button
                    type="button"
                    onClick={() => void handleClearWishlist()}
                    disabled={Boolean(selectorStatus?.running) || busy === "clear-wishlist"}
                    className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1 text-xs font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-50 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-900/60"
                  >
                    <Trash2 className="h-3 w-3" />
                    一键清空
                  </button>
                )}
              </div>
            </div>

            {dispatchPreview.length > 0 && (
              <div className="mt-3 rounded-xl border border-blue-200/70 bg-blue-50/40 px-3 py-2 text-[11px] dark:border-blue-900/60 dark:bg-blue-950/20">
                <div className="flex flex-wrap items-center gap-1.5 text-blue-800 dark:text-blue-200">
                  <span className="font-semibold">
                    预计首轮提交顺序（{dispatchOrder === "strict" ? "严格优先级" : "跨轮次交错"}）：
                  </span>
                  {dispatchPreview.slice(0, 8).map((item, idx) => (
                    <span
                      key={item.id}
                      className="inline-flex items-center gap-1 rounded-md border border-blue-200 bg-white px-1.5 py-0.5 text-[10px] text-slate-700 dark:border-blue-800 dark:bg-slate-900 dark:text-slate-200"
                    >
                      <span className="font-mono font-semibold text-blue-600 dark:text-blue-400">
                        {idx + 1}.
                      </span>
                      {item.course_name}
                      <span className="font-mono text-[9px] text-slate-400">
                        #{item.election_profile_id}
                      </span>
                    </span>
                  ))}
                  {dispatchPreview.length > 8 && (
                    <span className="text-[10px] text-slate-500 dark:text-slate-400">
                      等共 {dispatchPreview.length} 门
                    </span>
                  )}
                </div>
              </div>
            )}

            {wishlist.length > 0 && showScheduleGrid && (
              <div className="mt-3">
                <MiniScheduleGrid items={wishlist} />
              </div>
            )}

            {wishlist.length === 0 ? (
              <div className="mt-3 rounded-xl border border-dashed border-slate-300 px-4 py-6 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
                心愿单还是空的，请从上方课程池点击「+ 加入」构建你的抢课队列。
              </div>
            ) : (
              <ol className="mt-3 space-y-2">
                {wishlist.map((item, idx) => {
                  const statusMeta = ITEM_STATUS_META[item.status] ?? ITEM_STATUS_META.pending;
                  const isEditingGroup = editingGroupId === item.id;
                  return (
                    <li
                      key={item.id}
                      className={`rounded-xl border p-3 text-xs ${
                        item.status === "skipped"
                          ? "border-slate-200/70 bg-slate-100/60 opacity-75 dark:border-slate-800 dark:bg-slate-900/50"
                          : item.conflicts.length > 0
                            ? "border-amber-300 bg-amber-50/40 dark:border-amber-900 dark:bg-amber-950/20"
                            : "border-slate-200/80 bg-slate-50/50 dark:border-slate-800 dark:bg-slate-950/40"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex min-w-0 flex-1 items-start gap-2.5">
                          <span className="mt-0.5 flex h-5 w-5 shrink-0 items-center justify-center rounded-full bg-slate-200 font-mono text-[10px] font-bold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                            {idx + 1}
                          </span>
                          <div className="min-w-0 flex-1 space-y-1">
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-semibold text-slate-900 dark:text-slate-100">
                                {item.course_name}
                              </span>
                              <span className="font-mono text-[10px] text-slate-400">
                                #{item.election_profile_id}/{item.course_id}
                              </span>
                              <span
                                className={`rounded px-1.5 py-0.5 text-[10px] font-medium ${statusMeta.className}`}
                              >
                                {statusMeta.label}
                              </span>
                              {item.group_name && (
                                <span className="inline-flex items-center gap-0.5 rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300">
                                  <Layers className="h-2.5 w-2.5" />
                                  {item.group_name}
                                </span>
                              )}
                            </div>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              {item.teacher} · {item.schedule_text}
                            </div>
                            {item.conflicts.length > 0 && item.status !== "skipped" && (
                              <div className="flex items-center gap-1 text-[11px] font-medium text-amber-700 dark:text-amber-300">
                                <AlertTriangle className="h-3 w-3 shrink-0" />
                                时间冲突：
                                {item.conflicts
                                  .map((c) => `《${c.course_name}》(${c.overlap})`)
                                  .join("，")}
                              </div>
                            )}
                            {item.last_message && (
                              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                                {item.last_message}
                              </div>
                            )}

                            {isEditingGroup ? (
                              <div className="flex flex-wrap items-center gap-1.5 pt-1">
                                <input
                                  type="text"
                                  value={editingGroupValue}
                                  onChange={(e) => setEditingGroupValue(e.target.value)}
                                  placeholder="输入备选组名"
                                  className={`${INPUT_CLASS} w-32 py-1`}
                                />
                                {GROUP_PRESETS.map((preset) => (
                                  <button
                                    key={preset}
                                    type="button"
                                    onClick={() => setEditingGroupValue(preset)}
                                    className="rounded border border-indigo-200 bg-indigo-50 px-1.5 py-0.5 text-[10px] text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-900/60"
                                  >
                                    {preset}
                                  </button>
                                ))}
                                <button
                                  type="button"
                                  onClick={() => void handleSaveGroup(item.id, editingGroupValue)}
                                  className="rounded bg-blue-600 px-2 py-0.5 text-[10px] font-semibold text-white hover:bg-blue-700"
                                >
                                  保存
                                </button>
                                {item.group_name && (
                                  <button
                                    type="button"
                                    onClick={() => void handleSaveGroup(item.id, "")}
                                    className="rounded border border-slate-200 bg-white px-2 py-0.5 text-[10px] text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                                  >
                                    清除组
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => setEditingGroupId(null)}
                                  className="px-1.5 py-0.5 text-[10px] text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                                >
                                  取消
                                </button>
                              </div>
                            ) : (
                              <button
                                type="button"
                                onClick={() => {
                                  setEditingGroupId(item.id);
                                  setEditingGroupValue(item.group_name || "");
                                }}
                                className="inline-flex items-center gap-1 pt-0.5 text-[10px] text-indigo-600 hover:underline dark:text-indigo-400"
                              >
                                <Layers className="h-2.5 w-2.5" />
                                {item.group_name ? "修改备选组" : "设为互斥备选组"}
                              </button>
                            )}
                          </div>
                        </div>

                        <div className="flex items-center gap-1">
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => void handlePinWishlistTop(idx)}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                            title="置顶为最高优先级"
                          >
                            <ChevronsUp className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === 0}
                            onClick={() => void handleMoveWishlist(idx, -1)}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                            title="上移优先级"
                          >
                            <ArrowUp className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            disabled={idx === wishlist.length - 1}
                            onClick={() => void handleMoveWishlist(idx, 1)}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 disabled:opacity-40 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                            title="下移优先级"
                          >
                            <ArrowDown className="h-3.5 w-3.5" />
                          </button>
                          <button
                            type="button"
                            onClick={() => void handleDeleteWishlist(item.id)}
                            className="inline-flex h-7 w-7 items-center justify-center rounded-lg border border-rose-200 bg-rose-50 text-rose-600 hover:bg-rose-100 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-400 dark:hover:bg-rose-900/60"
                            title="移出心愿单"
                          >
                            <Trash2 className="h-3.5 w-3.5" />
                          </button>
                        </div>
                      </div>
                    </li>
                  );
                })}
              </ol>
            )}
          </section>

          {/* Recent Run History */}
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">最近运行历史</h2>
              <span className="text-[11px] text-slate-500 dark:text-slate-400">
                最多展示 10 条（SQLite 持久化）
              </span>
            </div>
            {runs.length === 0 ? (
              <p className="mt-2.5 text-xs text-slate-500 dark:text-slate-400">
                暂无运行记录。启动选课引擎后将自动保存每次执行统计。
              </p>
            ) : (
              <div className="mt-3 overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-slate-800 dark:text-slate-400">
                      <th className="py-1.5 pr-3 font-medium">开始时间</th>
                      <th className="py-1.5 pr-3 font-medium">模式</th>
                      <th className="py-1.5 pr-3 font-medium">状态</th>
                      <th className="py-1.5 pr-3 font-medium">成功/失败/请求</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800">
                    {runs.map((run) => (
                      <tr key={run.id} className="text-slate-700 dark:text-slate-300">
                        <td className="py-1.5 pr-3 font-mono text-[11px] text-slate-500 dark:text-slate-400">
                          {new Date(run.started_at).toLocaleString("zh-CN", { hour12: false })}
                        </td>
                        <td className="py-1.5 pr-3">
                          {run.mode === "sniper" ? "捡漏" : "定时"}
                        </td>
                        <td className="py-1.5 pr-3 font-mono text-[11px]">{run.state}</td>
                        <td className="py-1.5 pr-3 font-mono text-[11px]">
                          <span className="text-emerald-600 dark:text-emerald-400">
                            {run.succeeded_count}
                          </span>
                          /
                          <span className="text-rose-600 dark:text-rose-400">
                            {run.failed_count}
                          </span>
                          /{run.attempts}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </section>
        </div>

        {/* Right 2 cols: Strategy + Engine Control + SSE Log Terminal */}
        <div className="space-y-5 xl:col-span-2">
          <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">调度策略与引擎控制</h2>
              <span
                className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${stateMeta.className}`}
              >
                {stateMeta.label}
              </span>
            </div>

            <div className="mt-3 grid grid-cols-5 gap-2 text-center">
              {[
                { label: "已尝试", value: selectorStatus?.attempts ?? 0 },
                { label: "待抢", value: selectorStatus?.wishlist_counts.pending ?? 0 },
                { label: "已选上", value: selectorStatus?.wishlist_counts.success ?? 0 },
                { label: "跳过", value: selectorStatus?.wishlist_counts.skipped ?? 0 },
                { label: "失败", value: selectorStatus?.wishlist_counts.failed ?? 0 },
              ].map((stat) => (
                <div
                  key={stat.label}
                  className="rounded-xl border border-slate-200/80 bg-slate-50/70 py-2 dark:border-slate-800 dark:bg-slate-950/50"
                >
                  <div className="font-mono text-base font-bold text-slate-900 dark:text-slate-100">
                    {stat.value}
                  </div>
                  <div className="text-[10px] text-slate-500 dark:text-slate-400">{stat.label}</div>
                </div>
              ))}
            </div>

            <div className="mt-4 flex rounded-xl bg-slate-100 p-1 text-xs font-medium dark:bg-slate-950">
              <button
                type="button"
                onClick={() => setMode("sniper")}
                disabled={selectorStatus?.running}
                className={`flex flex-1 items-center justify-center gap-1 rounded-lg py-1.5 transition ${
                  mode === "sniper"
                    ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                    : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                }`}
              >
                <Zap className="h-3.5 w-3.5" />
                后台捡漏模式
              </button>
              <button
                type="button"
                onClick={() => setMode("scheduled")}
                disabled={selectorStatus?.running}
                className={`flex flex-1 items-center justify-center gap-1 rounded-lg py-1.5 transition ${
                  mode === "scheduled"
                    ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                    : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                }`}
              >
                <Clock className="h-3.5 w-3.5" />
                定时开抢模式
              </button>
            </div>

            <div className="mt-3 space-y-3 text-xs">
              <div>
                <label className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
                  调度顺序
                </label>
                <div className="flex rounded-xl bg-slate-100 p-1 text-[11px] font-medium dark:bg-slate-950">
                  <button
                    type="button"
                    onClick={() => setDispatchOrder("strict")}
                    disabled={selectorStatus?.running}
                    className={`flex-1 rounded-lg py-1 transition ${
                      dispatchOrder === "strict"
                        ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                        : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                    }`}
                  >
                    严格按优先级
                  </button>
                  <button
                    type="button"
                    onClick={() => setDispatchOrder("interleaved")}
                    disabled={selectorStatus?.running}
                    className={`flex-1 rounded-lg py-1 transition ${
                      dispatchOrder === "interleaved"
                        ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                        : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                    }`}
                  >
                    跨轮次交错（学长默认）
                  </button>
                </div>
              </div>

              {mode === "sniper" && (
                <div>
                  <label className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
                    捡漏方式
                  </label>
                  <div className="flex rounded-xl bg-slate-100 p-1 text-[11px] font-medium dark:bg-slate-950">
                    <button
                      type="button"
                      onClick={() => setSniperStrategy("monitor")}
                      disabled={selectorStatus?.running}
                      className={`flex-1 rounded-lg py-1 transition ${
                        sniperStrategy === "monitor"
                          ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                          : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                      }`}
                    >
                      余量监听秒抢（推荐）
                    </button>
                    <button
                      type="button"
                      onClick={() => setSniperStrategy("poll")}
                      disabled={selectorStatus?.running}
                      className={`flex-1 rounded-lg py-1 transition ${
                        sniperStrategy === "poll"
                          ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                          : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                      }`}
                    >
                      直接轮询提交
                    </button>
                  </div>
                </div>
              )}

              {mode === "scheduled" && (
                <div className="space-y-1.5">
                  <div className="flex items-center justify-between">
                    <label className="font-medium text-slate-600 dark:text-slate-400">
                      开抢时间（留空则立即开始）
                    </label>
                    {selectorStatus?.prewarmed && (
                      <span className="rounded bg-emerald-100 px-1.5 py-0.5 text-[10px] font-semibold text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300">
                        已预热
                      </span>
                    )}
                  </div>
                  <input
                    type="datetime-local"
                    value={startAt}
                    onChange={(e) => setStartAt(e.target.value)}
                    disabled={selectorStatus?.running}
                    className={`${INPUT_CLASS} w-full font-mono`}
                  />
                  <p className="text-[10px] text-slate-500 dark:text-slate-400">
                    将在开抢前 15 秒自动预激活所有涉及轮次并保持 Keep-Alive 连接，到点零延迟提交。
                  </p>
                </div>
              )}

              <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600 dark:text-slate-400">
                <input
                  type="checkbox"
                  checked={autoSkipConflicts}
                  onChange={(e) => setAutoSkipConflicts(e.target.checked)}
                  disabled={selectorStatus?.running}
                  className="rounded border-slate-300 dark:border-slate-600 dark:bg-slate-900"
                />
                选上后自动跳过时间冲突课程（同组备选始终自动跳过）
              </label>

              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
                    轮询间隔 ms（≥1000）
                  </label>
                  <input
                    type="number"
                    min={1000}
                    max={60000}
                    step={100}
                    value={intervalMs}
                    onChange={(e) => setIntervalMs(e.target.value)}
                    disabled={selectorStatus?.running}
                    className={`${INPUT_CLASS} w-full font-mono`}
                  />
                </div>
                <div>
                  <label className="mb-1 block font-medium text-slate-600 dark:text-slate-400">
                    随机抖动 Jitter ms
                  </label>
                  <input
                    type="number"
                    min={0}
                    max={5000}
                    step={50}
                    value={jitterMs}
                    onChange={(e) => setJitterMs(e.target.value)}
                    disabled={selectorStatus?.running}
                    className={`${INPUT_CLASS} w-full font-mono`}
                  />
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 pt-1">
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => void handlePreflight()}
                    disabled={busy === "preflight"}
                    className="inline-flex items-center gap-1 rounded-lg border border-indigo-200 bg-indigo-50 px-2.5 py-1 text-[11px] font-medium text-indigo-700 hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300 dark:hover:bg-indigo-900/60"
                  >
                    {busy === "preflight" ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <ShieldCheck className="h-3.5 w-3.5" />
                    )}
                    战前一键体检
                  </button>
                  <button
                    type="button"
                    onClick={() => void handleSyncServerTime()}
                    disabled={busy === "sync-time"}
                    className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-600 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                  >
                    <Clock className="h-3.5 w-3.5" />
                    校准时间
                  </button>
                  {serverTime?.ok && (
                    <span className="font-mono text-[10px] text-slate-500 dark:text-slate-400">
                      偏差 {serverTime.offset_ms >= 0 ? "+" : ""}
                      {serverTime.offset_ms}ms · RTT {serverTime.rtt_ms ?? "-"}ms
                    </span>
                  )}
                </div>

                <button
                  type="button"
                  onClick={() => void handleToggleNotify()}
                  className={`inline-flex items-center gap-1 rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
                    notifyEnabled
                      ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
                      : "border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
                  }`}
                >
                  {notifyEnabled ? (
                    <Bell className="h-3.5 w-3.5" />
                  ) : (
                    <BellOff className="h-3.5 w-3.5" />
                  )}
                  {notifyEnabled ? "桌面通知已开" : "开启桌面通知"}
                </button>

                <label className="inline-flex cursor-pointer items-center gap-1.5 text-[11px] text-slate-600 dark:text-slate-400">
                  <input
                    type="checkbox"
                    checked={soundEnabled}
                    onChange={(e) => onSoundEnabledChange(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  抢课成功提示音
                </label>
              </div>
            </div>

            {preflight && (
              <div className="mt-3 space-y-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 text-[11px] dark:border-slate-800 dark:bg-slate-950/50">
                <div className="grid grid-cols-2 gap-1.5">
                  <span
                    className={
                      preflight.auth.valid
                        ? "text-emerald-700 dark:text-emerald-300"
                        : "text-rose-700 dark:text-rose-300"
                    }
                  >
                    {preflight.auth.valid ? "✓ 会话有效" : "✗ 会话失效"}
                  </span>
                  <span className="font-mono text-slate-600 dark:text-slate-300">
                    {preflight.server_time.ok
                      ? `✓ 时钟 ${preflight.server_time.offset_ms >= 0 ? "+" : ""}${preflight.server_time.offset_ms}ms`
                      : "✗ 时钟未校准"}
                  </span>
                  <span
                    className={
                      preflight.activation.ok || preflight.activation.profile_ids.length === 0
                        ? "text-emerald-700 dark:text-emerald-300"
                        : "text-rose-700 dark:text-rose-300"
                    }
                  >
                    {preflight.activation.message}
                  </span>
                  <span className="text-slate-600 dark:text-slate-300">
                    余量：有 {preflight.summary.available_count} / 满 {preflight.summary.full_count}
                  </span>
                </div>
                {preflight.items.length > 0 && (
                  <div className="flex flex-wrap gap-1 pt-1">
                    {preflight.items.map((it) => (
                      <span
                        key={it.id}
                        className={`rounded px-1.5 py-0.5 text-[10px] ${
                          it.available === true
                            ? "bg-emerald-100 text-emerald-700 dark:bg-emerald-950/70 dark:text-emerald-300"
                            : it.available === false
                              ? "bg-rose-100 text-rose-700 dark:bg-rose-950/70 dark:text-rose-300"
                              : "bg-slate-200 text-slate-600 dark:bg-slate-800 dark:text-slate-300"
                        }`}
                      >
                        {it.course_name} {it.std_count ?? "?"}/{it.limit_count ?? "?"}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            )}

            {selectorStatus?.current_course && (
              <div className="mt-3 rounded-lg bg-blue-50 px-3 py-1.5 font-mono text-[11px] text-blue-700 dark:bg-blue-950/50 dark:text-blue-300">
                当前提交：{selectorStatus.current_course}
              </div>
            )}

            <div className="mt-4">
              {!selectorStatus?.running ? (
                <button
                  type="button"
                  onClick={() => void handleStartEngine()}
                  disabled={busy === "start"}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
                >
                  {busy === "start" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Play className="h-4 w-4" />
                  )}
                  启动选课引擎
                </button>
              ) : (
                <button
                  type="button"
                  onClick={() => void handleStopEngine()}
                  disabled={busy === "stop"}
                  className="inline-flex w-full items-center justify-center gap-2 rounded-xl bg-rose-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-rose-700 disabled:opacity-50"
                >
                  {busy === "stop" ? (
                    <Loader2 className="h-4 w-4 animate-spin" />
                  ) : (
                    <Square className="h-4 w-4" />
                  )}
                  安全停止
                </button>
              )}
            </div>
          </section>

          <LogTerminal
            events={events}
            sseConnected={sseConnected}
            onClear={onClearEvents}
            defaultFilter="selector"
          />
        </div>
      </div>
    </div>
  );
}
