import { useMemo, useState } from "react";
import {
  AlertTriangle,
  Award,
  BookOpenCheck,
  CalendarDays,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FlaskConical,
  GraduationCap,
  Loader2,
  Search,
} from "lucide-react";
import {
  activateProfile,
  fetchExams,
  fetchGrades,
  fetchPlan,
  getExamsIcsUrl,
  mockQuickLogin,
  type AuthStatus,
  type EndpointProfile,
  type ExamsResponse,
  type GradesResponse,
  type PlanCourseStatus,
  type PlanResponse,
} from "@/services/api";

interface AcademicPageProps {
  profiles: EndpointProfile[];
  activeProfile: EndpointProfile | null;
  authStatus: AuthStatus | null;
  onAuthStatusChange: (status: AuthStatus) => void;
  onProfilesChanged: () => Promise<void>;
  onGoToDashboard: () => void;
}

type AcademicTab = "grades" | "plan" | "exams";

const ACADEMIC_YEARS = [
  "2027-2028",
  "2026-2027",
  "2025-2026",
  "2024-2025",
  "2023-2024",
  "2022-2023",
];

const SELECT_CLASS =
  "rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 outline-none transition focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:focus:border-blue-400 dark:focus:bg-slate-900";

const INPUT_CLASS =
  "rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 text-xs text-slate-900 placeholder:text-slate-400 outline-none transition focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900";

function computeSemesterId(academicYear: string, term: "1" | "2"): number | null {
  if (!academicYear) return null;
  const startYear = Number.parseInt(academicYear.split("-")[0] ?? "", 10);
  if (Number.isNaN(startYear)) return null;
  const termNum = Number.parseInt(term, 10);
  return 404 + (startYear - 2025) * 40 + (termNum - 2) * 20;
}

function getCourseStatusStyle(status: PlanCourseStatus): string {
  switch (status) {
    case "in_progress":
      return "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300";
    case "retake":
      return "border-amber-300 bg-amber-50 text-amber-800 dark:border-amber-800 dark:bg-amber-950/60 dark:text-amber-300";
    case "grade_label":
      return "border-indigo-200 bg-indigo-50 text-indigo-700 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-300";
    case "passed":
      return "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300";
    default:
      return "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300";
  }
}

function downloadGradesCsv(data: GradesResponse) {
  const header = [
    "学年学期",
    "课程代码",
    "课程序号",
    "课程名称",
    "课程类别",
    "学分",
    "初修/总评",
    "最终成绩",
    "绩点",
  ];
  const rows = data.items.map((item) => [
    item.semester,
    item.course_code,
    item.course_no,
    item.course_name,
    item.course_type,
    item.credits ?? "",
    item.score_initial || item.score,
    item.score_final || item.score,
    item.gpa ?? "",
  ]);
  const csv = [header, ...rows]
    .map((cols) => cols.map((c) => `"${String(c).replaceAll('"', '""')}"`).join(","))
    .join("\r\n");
  const blob = new Blob(["\uFEFF" + csv], { type: "text/csv;charset=utf-8;" });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = `suep-grades-${data.semester_id || "all"}.csv`;
  a.click();
  URL.revokeObjectURL(url);
}

interface SemesterSelectorProps {
  emptyLabel: string;
  academicYear: string;
  term: "1" | "2";
  onAcademicYearChange: (year: string) => void;
  onTermChange: (term: "1" | "2") => void;
}

function SemesterSelector({
  emptyLabel,
  academicYear,
  term,
  onAcademicYearChange,
  onTermChange,
}: SemesterSelectorProps) {
  const sid = computeSemesterId(academicYear, term);

  return (
    <div className="flex flex-wrap items-center gap-2">
      <select
        value={academicYear}
        onChange={(e) => onAcademicYearChange(e.target.value)}
        className={SELECT_CLASS}
        aria-label="选择学年"
      >
        <option value="" className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
          {emptyLabel}
        </option>
        {ACADEMIC_YEARS.map((year) => (
          <option
            key={year}
            value={year}
            className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100"
          >
            {year}学年
          </option>
        ))}
      </select>

      {academicYear && (
        <select
          value={term}
          onChange={(e) => onTermChange(e.target.value === "2" ? "2" : "1")}
          className={SELECT_CLASS}
          aria-label="选择第几学期"
        >
          <option value="1" className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
            第1学期（秋季）
          </option>
          <option value="2" className="bg-white text-slate-900 dark:bg-slate-950 dark:text-slate-100">
            第2学期（春季）
          </option>
        </select>
      )}

      {academicYear && sid !== null && (
        <span className="rounded-lg border border-slate-200 bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300">
          {academicYear}-{term} · ID {sid}
        </span>
      )}
    </div>
  );
}

export default function AcademicPage({
  profiles,
  activeProfile,
  authStatus,
  onAuthStatusChange,
  onProfilesChanged,
  onGoToDashboard,
}: AcademicPageProps) {
  const [tab, setTab] = useState<AcademicTab>("grades");
  const [academicYear, setAcademicYear] = useState("");
  const [term, setTerm] = useState<"1" | "2">("1");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const [grades, setGrades] = useState<GradesResponse | null>(null);
  const [plan, setPlan] = useState<PlanResponse | null>(null);
  const [exams, setExams] = useState<ExamsResponse | null>(null);

  const [onlyDeficitCategories, setOnlyDeficitCategories] = useState(false);
  const [showPassedCourses, setShowPassedCourses] = useState(false);
  const [planKeyword, setPlanKeyword] = useState("");
  const [expandedCategories, setExpandedCategories] = useState<Record<string, boolean>>({});

  const mockProfile = profiles.find((p) => p.is_mock) ?? null;
  const semesterParam = academicYear ? `${academicYear}-${term}` : "";

  const handleTryMock = async () => {
    if (!mockProfile) return;
    setBusy(true);
    setError(null);
    try {
      await activateProfile(mockProfile.id);
      await onProfilesChanged();
      const loginRes = await mockQuickLogin();
      onAuthStatusChange(loginRes.status);
    } catch (err) {
      setError(err instanceof Error ? err.message : "切换 Mock 失败");
    } finally {
      setBusy(false);
    }
  };

  const handleQueryGrades = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetchGrades(semesterParam);
      setGrades(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "查询成绩失败");
    } finally {
      setBusy(false);
    }
  };

  const handleQueryPlan = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetchPlan();
      setPlan(res);
      const initialExpanded: Record<string, boolean> = {};
      for (const cat of res.categories) {
        initialExpanded[cat.name] = cat.has_deficit || cat.pending_count > 0;
      }
      setExpandedCategories(initialExpanded);
    } catch (err) {
      setError(err instanceof Error ? err.message : "查询培养方案失败");
    } finally {
      setBusy(false);
    }
  };

  const handleQueryExams = async () => {
    setBusy(true);
    setError(null);
    try {
      const res = await fetchExams(semesterParam);
      setExams(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : "查询考试安排失败");
    } finally {
      setBusy(false);
    }
  };

  const filteredPlanCategories = useMemo(() => {
    if (!plan) return [];
    const kw = planKeyword.trim().toLowerCase();
    return plan.categories
      .filter((cat) => (!onlyDeficitCategories ? true : cat.has_deficit || cat.pending_count > 0))
      .map((cat) => {
        const visibleCourses = cat.courses.filter((course) => {
          if (!showPassedCourses && course.status === "passed") return false;
          if (!kw) return true;
          return (
            course.course_name.toLowerCase().includes(kw) ||
            course.course_code.toLowerCase().includes(kw) ||
            cat.name.toLowerCase().includes(kw)
          );
        });
        const categoryMatchesKeyword = !kw || cat.name.toLowerCase().includes(kw);
        return {
          ...cat,
          visibleCourses,
          keep: categoryMatchesKeyword || visibleCourses.length > 0,
        };
      })
      .filter((cat) => cat.keep);
  }, [plan, onlyDeficitCategories, showPassedCourses, planKeyword]);

  const toggleCategory = (name: string) => {
    setExpandedCategories((prev) => ({
      ...prev,
      [name]: !prev[name],
    }));
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
              <GraduationCap className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold">教务查询中心（Phase 4 扩展模块）</h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                复用统一底座与会话 · 当前通道：{activeProfile?.name ?? "默认"}
              </p>
            </div>
          </div>

          {!authStatus?.authenticated && (
            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onGoToDashboard}
                className="rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 dark:hover:bg-blue-500"
              >
                前往连接 VPN 并登录
              </button>
              {mockProfile && (
                <button
                  type="button"
                  onClick={() => void handleTryMock()}
                  disabled={busy}
                  className="inline-flex items-center gap-1 rounded-xl border border-amber-200 bg-amber-50 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-100 disabled:opacity-50 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300 dark:hover:bg-amber-900/50"
                >
                  <FlaskConical className="h-3.5 w-3.5" />
                  一键用 Mock 体验
                </button>
              )}
            </div>
          )}
        </div>

        <div className="mt-4 flex rounded-xl bg-slate-100 p-1 text-xs font-medium dark:bg-slate-950">
          {[
            { id: "grades" as const, label: "成绩与 GPA", icon: Award },
            { id: "plan" as const, label: "培养方案学分", icon: BookOpenCheck },
            { id: "exams" as const, label: "期末考试安排", icon: CalendarDays },
          ].map((item) => {
            const Icon = item.icon;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => {
                  setTab(item.id);
                  setError(null);
                }}
                className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-1.5 transition ${
                  tab === item.id
                    ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
                    : "text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
                }`}
              >
                <Icon className="h-3.5 w-3.5" />
                {item.label}
              </button>
            );
          })}
        </div>
      </section>

      {error && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{error}</span>
        </div>
      )}

      {/* Grades Tab */}
      {tab === "grades" && (
        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <SemesterSelector
                emptyLabel="全部学期"
                academicYear={academicYear}
                term={term}
                onAcademicYearChange={setAcademicYear}
                onTermChange={setTerm}
              />
              <button
                type="button"
                onClick={() => void handleQueryGrades()}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 dark:hover:bg-blue-500"
              >
                {busy ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <Search className="h-3.5 w-3.5" />
                )}
                查询成绩
              </button>
            </div>
            {grades && grades.items.length > 0 && (
              <button
                type="button"
                onClick={() => downloadGradesCsv(grades)}
                className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                <Download className="h-3.5 w-3.5" />
                导出 CSV
              </button>
            )}
          </div>

          {grades && (
            <>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                当前范围：<span className="font-medium text-slate-700 dark:text-slate-200">{grades.semester_hint}</span>
              </div>

              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                {[
                  { label: "课程总数", value: String(grades.summary.total_courses) },
                  { label: "修读学分", value: String(grades.summary.total_credits) },
                  { label: "加权 GPA", value: String(grades.summary.weighted_gpa ?? "-") },
                  {
                    label: "挂科 / 补考通过",
                    value: `${grades.summary.failed_count} / ${grades.summary.retake_count ?? 0}`,
                  },
                ].map((stat) => (
                  <div
                    key={stat.label}
                    className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 text-center dark:border-slate-800 dark:bg-slate-950/50"
                  >
                    <div className="font-mono text-lg font-bold text-slate-900 dark:text-slate-100">
                      {stat.value}
                    </div>
                    <div className="text-[11px] text-slate-500 dark:text-slate-400">
                      {stat.label}
                    </div>
                  </div>
                ))}
              </div>

              {grades.items.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
                  当前所选范围（{grades.semester_hint}）暂未查询到成绩记录。可尝试切换到「全部学期」或其他学年学期。
                </div>
              ) : (
                <div className="overflow-x-auto rounded-xl border border-slate-200/80 dark:border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-[11px] text-slate-500 dark:bg-slate-950 dark:text-slate-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">学期</th>
                        <th className="px-3 py-2 font-medium">课程名称</th>
                        <th className="px-3 py-2 font-medium">类别</th>
                        <th className="px-3 py-2 font-medium">学分</th>
                        <th className="px-3 py-2 font-medium">成绩</th>
                        <th className="px-3 py-2 font-medium">绩点</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800">
                      {grades.items.map((item, idx) => (
                        <tr
                          key={`${item.course_no || item.course_code}-${idx}`}
                          className={
                            item.failed
                              ? "bg-rose-50/70 text-rose-800 dark:bg-rose-950/30 dark:text-rose-300"
                              : item.retake_passed
                                ? "bg-purple-50/60 text-purple-900 dark:bg-purple-950/25 dark:text-purple-200"
                                : "text-slate-700 dark:text-slate-300"
                          }
                        >
                          <td className="px-3 py-2 text-[11px] text-slate-500 dark:text-slate-400">
                            {item.semester}
                          </td>
                          <td className="px-3 py-2 font-medium">
                            <span>{item.course_name}</span>
                            <span className="ml-1.5 font-mono text-[10px] opacity-60">
                              {item.course_no || item.course_code}
                            </span>
                            {item.retake_passed && (
                              <span className="ml-2 inline-flex rounded-md border border-purple-200 bg-purple-100 px-1.5 py-0.5 text-[10px] font-semibold text-purple-700 dark:border-purple-800 dark:bg-purple-900/50 dark:text-purple-300">
                                补考通过
                              </span>
                            )}
                            {item.failed && (
                              <span className="ml-2 inline-flex rounded-md border border-rose-200 bg-rose-100 px-1.5 py-0.5 text-[10px] font-semibold text-rose-700 dark:border-rose-800 dark:bg-rose-900/50 dark:text-rose-300">
                                不及格
                              </span>
                            )}
                          </td>
                          <td className="px-3 py-2 text-[11px]">{item.course_type}</td>
                          <td className="px-3 py-2 font-mono">{item.credits ?? "-"}</td>
                          <td className="px-3 py-2 font-mono font-semibold">{item.score}</td>
                          <td className="px-3 py-2 font-mono">{item.gpa ?? "-"}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>
      )}

      {/* Study Plan Tab */}
      {tab === "plan" && (
        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <p className="text-xs text-slate-500 dark:text-slate-400">
              按培养方案大类层级展示学分进度，默认隐藏已通过的课程，聚焦缺额大类与在读/未修/需重修科目。
            </p>
            <button
              type="button"
              onClick={() => void handleQueryPlan()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 dark:hover:bg-blue-500"
            >
              {busy ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <BookOpenCheck className="h-3.5 w-3.5" />
              )}
              查询培养方案
            </button>
          </div>

          {plan && (
            <>
              <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
                <div className="rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 text-center dark:border-slate-800 dark:bg-slate-950/50">
                  <div className="font-mono text-lg font-bold text-slate-900 dark:text-slate-100">
                    {plan.completed_categories} / {plan.total_categories}
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    已修满 / 总大类
                  </div>
                </div>
                <div className="rounded-xl border border-amber-200/80 bg-amber-50/60 p-3 text-center dark:border-amber-900/70 dark:bg-amber-950/30">
                  <div className="font-mono text-lg font-bold text-amber-700 dark:text-amber-300">
                    {plan.deficit_categories}
                  </div>
                  <div className="text-[11px] text-amber-700/80 dark:text-amber-300/80">
                    缺额大类
                  </div>
                </div>
                <div className="rounded-xl border border-blue-200/80 bg-blue-50/60 p-3 text-center dark:border-blue-900/70 dark:bg-blue-950/30">
                  <div className="font-mono text-lg font-bold text-blue-700 dark:text-blue-300">
                    {plan.in_progress_count} / {plan.uncompleted_count}
                  </div>
                  <div className="text-[11px] text-blue-700/80 dark:text-blue-300/80">
                    在读 / 未修
                  </div>
                </div>
                <div className="rounded-xl border border-rose-200/80 bg-rose-50/60 p-3 text-center dark:border-rose-900/70 dark:bg-rose-950/30">
                  <div className="font-mono text-lg font-bold text-rose-700 dark:text-rose-300">
                    {plan.retake_count}
                  </div>
                  <div className="text-[11px] text-rose-700/80 dark:text-rose-300/80">
                    需重修
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-slate-200/80 bg-slate-50/60 px-3 py-2.5 dark:border-slate-800 dark:bg-slate-950/40">
                <div className="flex flex-wrap items-center gap-4 text-xs text-slate-700 dark:text-slate-300">
                  <label className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                    <input
                      type="checkbox"
                      checked={onlyDeficitCategories}
                      onChange={(e) => setOnlyDeficitCategories(e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500 dark:border-slate-600 dark:bg-slate-900"
                    />
                    仅看缺额大类
                  </label>
                  <label className="inline-flex cursor-pointer items-center gap-1.5 select-none">
                    <input
                      type="checkbox"
                      checked={showPassedCourses}
                      onChange={(e) => setShowPassedCourses(e.target.checked)}
                      className="rounded border-slate-300 text-blue-600 focus:ring-blue-500 dark:border-slate-600 dark:bg-slate-900"
                    />
                    显示已通过课程
                  </label>
                </div>
                <input
                  type="text"
                  value={planKeyword}
                  onChange={(e) => setPlanKeyword(e.target.value)}
                  placeholder="搜索大类、课程名或代码..."
                  className={`${INPUT_CLASS} w-52`}
                />
              </div>

              {filteredPlanCategories.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
                  没有符合当前筛选条件的培养方案大类或课程。
                </div>
              ) : (
                <div className="space-y-3">
                  {filteredPlanCategories.map((cat) => {
                    const hasReq = cat.required_credits !== null && cat.required_credits > 0;
                    const progressPct = hasReq
                      ? Math.min(
                          100,
                          Math.max(
                            0,
                            ((cat.completed_credits ?? 0) / (cat.required_credits ?? 1)) * 100,
                          ),
                        )
                      : cat.status === "completed"
                        ? 100
                        : 0;
                    const isExpanded = Boolean(expandedCategories[cat.name]);
                    const hasVisibleCourses = cat.visibleCourses.length > 0;

                    return (
                      <div
                        key={cat.name}
                        className={`overflow-hidden rounded-xl border transition ${
                          cat.has_deficit
                            ? "border-amber-300/80 bg-amber-50/30 dark:border-amber-900/80 dark:bg-amber-950/15"
                            : cat.status === "completed"
                              ? "border-emerald-200/90 bg-emerald-50/30 dark:border-emerald-900/70 dark:bg-emerald-950/15"
                              : "border-slate-200 bg-slate-50/40 dark:border-slate-800 dark:bg-slate-950/30"
                        }`}
                      >
                        <button
                          type="button"
                          onClick={() => toggleCategory(cat.name)}
                          className="flex w-full flex-wrap items-center justify-between gap-3 px-4 py-3 text-left transition hover:bg-black/[0.02] dark:hover:bg-white/[0.03]"
                        >
                          <div className="flex min-w-[200px] items-center gap-2">
                            {hasVisibleCourses ? (
                              isExpanded ? (
                                <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
                              ) : (
                                <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
                              )
                            ) : (
                              <CheckCircle2 className="h-4 w-4 shrink-0 text-emerald-500" />
                            )}
                            <span className="text-xs font-semibold text-slate-900 dark:text-slate-100">
                              {cat.name}
                            </span>
                            {cat.pending_count > 0 && (
                              <span className="rounded-md bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                                待完成 {cat.pending_count}
                              </span>
                            )}
                          </div>

                          <div className="flex flex-wrap items-center gap-3">
                            {(cat.required_credits !== null || cat.completed_credits !== null) && (
                              <div className="flex items-center gap-2">
                                <div className="h-1.5 w-24 overflow-hidden rounded-full bg-slate-200 dark:bg-slate-800">
                                  <div
                                    className={`h-full rounded-full transition-all ${
                                      cat.has_deficit ? "bg-amber-500" : "bg-emerald-500"
                                    }`}
                                    style={{ width: `${progressPct}%` }}
                                  />
                                </div>
                                <span className="font-mono text-[11px] text-slate-600 dark:text-slate-400">
                                  {cat.completed_credits ?? "-"} / {cat.required_credits ?? "-"} 学分
                                </span>
                              </div>
                            )}

                            {cat.has_deficit ? (
                              <span className="inline-flex rounded-full border border-amber-300 bg-amber-100 px-2.5 py-0.5 text-[11px] font-semibold text-amber-800 dark:border-amber-800 dark:bg-amber-950/70 dark:text-amber-300">
                                {cat.deficit_text || `缺 ${cat.deficit_credits ?? ""} 学分`}
                              </span>
                            ) : cat.status === "completed" ? (
                              <span className="inline-flex rounded-full border border-emerald-200 bg-emerald-100 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-700 dark:border-emerald-800 dark:bg-emerald-950/70 dark:text-emerald-300">
                                已修满
                              </span>
                            ) : null}
                          </div>
                        </button>

                        {isExpanded && hasVisibleCourses && (
                          <div className="border-t border-slate-200/70 px-4 py-2.5 dark:border-slate-800/80">
                            <div className="space-y-1.5 border-l-2 border-slate-200 pl-3 dark:border-slate-700">
                              {cat.visibleCourses.map((course, idx) => (
                                <div
                                  key={`${course.course_code}-${course.course_name}-${idx}`}
                                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg bg-white/80 px-3 py-2 text-xs dark:bg-slate-900/70"
                                >
                                  <div className="flex flex-wrap items-center gap-2">
                                    <span className="font-medium text-slate-900 dark:text-slate-100">
                                      {course.course_name}
                                    </span>
                                    <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500">
                                      {course.course_code}
                                    </span>
                                  </div>
                                  <div className="flex items-center gap-2">
                                    <span className="font-mono text-[11px] text-slate-500 dark:text-slate-400">
                                      {course.credits ?? "-"} 学分
                                    </span>
                                    <span
                                      className={`inline-flex rounded-md border px-2 py-0.5 text-[10px] font-semibold ${getCourseStatusStyle(course.status)}`}
                                    >
                                      {course.status_label}
                                    </span>
                                  </div>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              )}
            </>
          )}
        </section>
      )}

      {/* Exams Tab */}
      {tab === "exams" && (
        <section className="space-y-4 rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex flex-wrap items-center gap-2">
              <SemesterSelector
                emptyLabel="当前默认学期"
                academicYear={academicYear}
                term={term}
                onAcademicYearChange={setAcademicYear}
                onTermChange={setTerm}
              />
              <button
                type="button"
                onClick={() => void handleQueryExams()}
                disabled={busy}
                className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 dark:hover:bg-blue-500"
              >
                {busy ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <CalendarDays className="h-3.5 w-3.5" />
                )}
                查询考试安排
              </button>
            </div>

            {exams && exams.items.length > 0 && (
              <a
                href={getExamsIcsUrl(semesterParam)}
                download="suep-exams.ics"
                className="inline-flex items-center gap-1 rounded-xl border border-emerald-200 bg-emerald-50 px-3 py-1.5 text-xs font-medium text-emerald-700 hover:bg-emerald-100 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300 dark:hover:bg-emerald-900/60"
              >
                <Download className="h-3.5 w-3.5" />
                导出 .ics 日历
              </a>
            )}
          </div>

          {exams && (
            <>
              <div className="text-[11px] text-slate-500 dark:text-slate-400">
                当前范围：<span className="font-medium text-slate-700 dark:text-slate-200">{exams.semester_hint}</span>
              </div>

              {exams.items.length === 0 ? (
                <div className="rounded-xl border border-dashed border-slate-300 px-4 py-8 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
                  所选学期（{exams.semester_hint}）暂未发布期末考试安排，或教务系统当前无考试记录。
                </div>
              ) : (
                <div className="overflow-x-auto rounded-xl border border-slate-200/80 dark:border-slate-800">
                  <table className="w-full text-left text-xs">
                    <thead className="bg-slate-50 text-[11px] text-slate-500 dark:bg-slate-950 dark:text-slate-400">
                      <tr>
                        <th className="px-3 py-2 font-medium">课程名称</th>
                        <th className="px-3 py-2 font-medium">类型</th>
                        <th className="px-3 py-2 font-medium">日期</th>
                        <th className="px-3 py-2 font-medium">时间</th>
                        <th className="px-3 py-2 font-medium">考场地点</th>
                        <th className="px-3 py-2 font-medium">座位</th>
                        <th className="px-3 py-2 font-medium">状态 / 说明</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200/70 dark:divide-slate-800">
                      {exams.items.map((item, idx) => (
                        <tr
                          key={`${item.course_no}-${idx}`}
                          className="text-slate-700 dark:text-slate-300"
                        >
                          <td className="px-3 py-2 font-medium">
                            {item.course_name}
                            <span className="ml-1.5 font-mono text-[10px] opacity-60">
                              {item.course_no}
                            </span>
                          </td>
                          <td className="px-3 py-2 text-[11px]">{item.exam_type}</td>
                          <td className="px-3 py-2 font-mono">{item.exam_date || "-"}</td>
                          <td className="px-3 py-2 font-mono">{item.exam_time || "-"}</td>
                          <td className="px-3 py-2">{item.room || "-"}</td>
                          <td className="px-3 py-2 font-mono font-semibold">{item.seat || "-"}</td>
                          <td className="px-3 py-2 text-[11px] text-slate-500 dark:text-slate-400">
                            {item.status || "-"}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </>
          )}
        </section>
      )}
    </div>
  );
}
