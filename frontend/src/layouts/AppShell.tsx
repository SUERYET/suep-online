import type { ReactNode } from "react";
import {
  Activity,
  CalendarClock,
  Globe,
  GraduationCap,
  KeyRound,
  LayoutDashboard,
  Loader2,
  Moon,
  RefreshCw,
  Settings,
  Shield,
  Sun,
  Wifi,
  WifiOff,
} from "lucide-react";
import type { AuthStatus, NetworkProbeResult, VpnStatus } from "@/services/api";

export type NavTab = "dashboard" | "selector" | "academic" | "browser" | "settings";

interface AppShellProps {
  activeTab: NavTab;
  onTabChange: (tab: NavTab) => void;
  darkMode: boolean;
  onToggleDarkMode: () => void;
  backendOnline: boolean;
  vpnStatus: VpnStatus | null;
  authStatus: AuthStatus | null;
  probeResult: NetworkProbeResult | null;
  probing: boolean;
  onProbe: () => void;
  onRefreshAll: () => void;
  children: ReactNode;
}

const isElectronRuntime =
  typeof window !== "undefined" && Boolean(window.suepDesktop?.isElectron);

const NAV_ITEMS: Array<{ id: NavTab; label: string; badge?: string; icon: typeof LayoutDashboard }> = [
  { id: "dashboard", label: "概览与连接", icon: LayoutDashboard },
  { id: "selector", label: "选课控制台", icon: CalendarClock },
  { id: "academic", label: "教务查询", icon: GraduationCap },
  {
    id: "browser",
    label: "校园网浏览器",
    badge: isElectronRuntime ? "已隔离" : "桌面端",
    icon: Globe,
  },
  { id: "settings", label: "通道与隔离设置", icon: Settings },
];

export default function AppShell({
  activeTab,
  onTabChange,
  darkMode,
  onToggleDarkMode,
  backendOnline,
  vpnStatus,
  authStatus,
  probeResult,
  probing,
  onProbe,
  onRefreshAll,
  children,
}: AppShellProps) {
  const probeColor =
    probeResult?.state === "campus_ready"
      ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
      : probeResult?.state === "public_selection_only"
        ? "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300"
        : probeResult?.state === "offline"
          ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300"
          : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300";

  const probeDot =
    probeResult?.state === "campus_ready"
      ? "bg-emerald-500"
      : probeResult?.state === "public_selection_only"
        ? "bg-amber-500"
        : probeResult?.state === "offline"
          ? "bg-rose-500"
          : "bg-slate-400";

  const probeText = probing
    ? "正在探测网络..."
    : probeResult?.state === "campus_ready"
      ? `校园网/VPN 就绪${probeResult.jw.latency_ms !== null ? ` · ${probeResult.jw.latency_ms}ms` : ""}`
      : probeResult?.state === "public_selection_only"
        ? "仅公网选课可达"
        : probeResult?.state === "offline"
          ? "教务不可达"
          : "点击探测网络";

  const vpnBadgeClass =
    vpnStatus?.state === "connected"
      ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
      : vpnStatus?.state === "starting" || vpnStatus?.state === "stopping"
        ? "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300"
        : vpnStatus?.state === "error"
          ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300"
          : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300";

  const vpnLabel =
    vpnStatus?.state === "connected"
      ? `VPN :${vpnStatus.bind_port}`
      : vpnStatus?.state === "starting"
        ? "VPN 连接中"
        : vpnStatus?.state === "stopping"
          ? "VPN 断开中"
          : vpnStatus?.state === "error"
            ? "VPN 异常"
            : "VPN 未连接";

  const authBadgeClass = authStatus?.valid
    ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
    : authStatus?.authenticated
      ? "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300"
      : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300";

  const authLabel = authStatus?.valid
    ? "会话有效"
    : authStatus?.authenticated
      ? "待验证 Cookie"
      : "未登录教务";

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-slate-950 dark:text-slate-100">
      <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200/80 bg-white dark:border-slate-800 dark:bg-slate-950 md:flex">
        <div className="flex h-16 items-center gap-3 border-b border-slate-200/80 px-5 dark:border-slate-800">
          <img
            src="/icon.png"
            alt="SUEP Online"
            className="h-9 w-9 shrink-0 rounded-xl object-contain"
          />
          <div>
            <div className="text-sm font-semibold leading-tight">SUEP Online</div>
            <div className="text-[11px] text-slate-500 dark:text-slate-400">
              v0.1.0 · 一站式桌面端
            </div>
          </div>
        </div>

        <nav className="flex-1 space-y-1 p-3">
          {NAV_ITEMS.map((item) => {
            const Icon = item.icon;
            const active = activeTab === item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => onTabChange(item.id)}
                className={`flex w-full items-center justify-between rounded-xl px-3 py-2.5 text-sm font-medium transition ${
                  active
                    ? "bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300"
                    : "text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-900"
                }`}
              >
                <span className="flex items-center gap-2.5">
                  <Icon className="h-4 w-4" />
                  {item.label}
                </span>
                {item.badge && (
                  <span className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                    {item.badge}
                  </span>
                )}
              </button>
            );
          })}
        </nav>

        <div className="m-3 space-y-2">
          <div className="rounded-xl border border-emerald-200/80 bg-emerald-50/70 p-3 text-xs text-emerald-800 dark:border-emerald-900/70 dark:bg-emerald-950/40 dark:text-emerald-300">
            <div className="flex items-center gap-1.5 font-medium">
              <Shield className="h-3.5 w-3.5" />
              FlClash 隔离保护已启用
            </div>
            <p className="mt-1 text-[11px] leading-relaxed opacity-85">
              仅监听 127.0.0.1，不修改系统代理或虚拟网卡。
            </p>
          </div>
          <a
            href="https://github.com/sueryet/suep-online"
            target="_blank"
            rel="noreferrer"
            className="block rounded-lg px-2 py-1 text-center text-[11px] text-slate-500 transition hover:bg-slate-100 hover:text-slate-700 dark:text-slate-400 dark:hover:bg-slate-900 dark:hover:text-slate-200"
          >
            GPL-3.0 免费开源 · 严禁倒卖
          </a>
        </div>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-20 border-b border-slate-200/80 bg-white/85 backdrop-blur dark:border-slate-800 dark:bg-slate-950/85">
          <div className="flex h-16 items-center justify-between gap-3 px-4 sm:px-6">
            <div className="flex items-center gap-2 md:hidden">
              <img
                src="/icon.png"
                alt="SUEP Online"
                className="h-8 w-8 shrink-0 rounded-lg object-contain"
              />
              <span className="text-sm font-semibold">SUEP Online</span>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={onProbe}
                disabled={probing || !backendOnline}
                className={`inline-flex items-center gap-2 rounded-full border px-3 py-1 text-xs font-medium transition hover:opacity-90 disabled:opacity-60 ${probeColor}`}
                title="点击立即执行三态网络探测"
              >
                {probing ? (
                  <Loader2 className="h-3 w-3 animate-spin" />
                ) : (
                  <span className={`h-2 w-2 rounded-full ${probeDot}`} />
                )}
                {probeText}
              </button>

              <span
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium sm:inline-flex ${vpnBadgeClass}`}
              >
                {vpnStatus?.state === "connected" ? (
                  <Wifi className="h-3.5 w-3.5" />
                ) : (
                  <WifiOff className="h-3.5 w-3.5" />
                )}
                {vpnLabel}
              </span>

              <span
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium lg:inline-flex ${authBadgeClass}`}
              >
                <KeyRound className="h-3.5 w-3.5" />
                {authLabel}
              </span>

              <span
                className={`hidden items-center gap-1.5 rounded-full border px-2.5 py-1 text-xs font-medium xl:inline-flex ${
                  backendOnline
                    ? "border-slate-200 bg-white text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
                    : "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-300"
                }`}
              >
                <Activity className="h-3.5 w-3.5" />
                {backendOnline ? "后端 18000" : "后端离线"}
              </span>
            </div>

            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={onRefreshAll}
                className="inline-flex h-8 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                title="刷新状态"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                <span className="hidden sm:inline">刷新</span>
              </button>
              <button
                type="button"
                onClick={onToggleDarkMode}
                className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 transition hover:bg-slate-100 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
                aria-label="切换亮暗主题"
              >
                {darkMode ? <Sun className="h-4 w-4" /> : <Moon className="h-4 w-4" />}
              </button>
            </div>
          </div>

          <div className="flex gap-1 border-t border-slate-200/70 px-3 py-2 md:hidden dark:border-slate-800">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                onClick={() => onTabChange(item.id)}
                className={`flex-1 rounded-lg px-2 py-1.5 text-xs font-medium ${
                  activeTab === item.id
                    ? "bg-blue-50 text-blue-700 dark:bg-blue-950/70 dark:text-blue-300"
                    : "text-slate-600 dark:text-slate-400"
                }`}
              >
                {item.label}
              </button>
            ))}
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 space-y-5 p-4 sm:p-6">{children}</main>
      </div>
    </div>
  );
}
