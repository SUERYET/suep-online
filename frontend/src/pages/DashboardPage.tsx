import { Activity, Loader2, Radar, Zap } from "lucide-react";
import AuthPanel from "@/components/AuthPanel";
import LogTerminal from "@/components/LogTerminal";
import VpnPanel from "@/components/VpnPanel";
import type {
  AuthStatus,
  CredentialMetadata,
  EndpointProfile,
  EventRecord,
  NetworkProbeResult,
  VpnStatus,
} from "@/services/api";

interface DashboardPageProps {
  vpnStatus: VpnStatus | null;
  authStatus: AuthStatus | null;
  activeProfile: EndpointProfile | null;
  probeResult: NetworkProbeResult | null;
  probing: boolean;
  sharedUsername: string;
  sharedPassword: string;
  credentialMeta: CredentialMetadata | null;
  rememberCredentials: boolean;
  autoConnectOnLaunch: boolean;
  quickConnecting: boolean;
  quickConnectStatus: { kind: "info" | "ok" | "err"; text: string } | null;
  events: EventRecord[];
  sseConnected: boolean;
  onUsernameChange: (value: string) => void;
  onPasswordChange: (value: string) => void;
  onRememberCredentialsChange: (value: boolean) => void;
  onCredentialMetaChange: (meta: CredentialMetadata) => void;
  onAutoConnectOnLaunchChange: (value: boolean) => void;
  onQuickConnectAll: () => void;
  onVpnStatusChange: (status: VpnStatus) => void;
  onAuthStatusChange: (status: AuthStatus) => void;
  onProbe: () => void;
  onClearEvents: () => void;
}

export default function DashboardPage({
  vpnStatus,
  authStatus,
  activeProfile,
  probeResult,
  probing,
  sharedUsername,
  sharedPassword,
  credentialMeta,
  rememberCredentials,
  autoConnectOnLaunch,
  quickConnecting,
  quickConnectStatus,
  events,
  sseConnected,
  onUsernameChange,
  onPasswordChange,
  onRememberCredentialsChange,
  onCredentialMetaChange,
  onAutoConnectOnLaunchChange,
  onQuickConnectAll,
  onVpnStatusChange,
  onAuthStatusChange,
  onProbe,
  onClearEvents,
}: DashboardPageProps) {
  const canQuickConnect =
    Boolean(credentialMeta?.saved) || Boolean(sharedUsername.trim() && sharedPassword);
  const bannerStyle =
    probeResult?.state === "campus_ready"
      ? "border-emerald-200 bg-emerald-50/70 text-emerald-900 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-200"
      : probeResult?.state === "public_selection_only"
        ? "border-amber-200 bg-amber-50/70 text-amber-900 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-200"
        : probeResult?.state === "offline"
          ? "border-rose-200 bg-rose-50/70 text-rose-900 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-200"
          : "border-slate-200 bg-white text-slate-900 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-100";

  return (
    <div className="space-y-5">
      <section className={`rounded-2xl border p-5 shadow-xs ${bannerStyle}`}>
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-start gap-3">
            <div className="mt-0.5 flex h-9 w-9 shrink-0 items-center justify-center rounded-xl bg-black/5 dark:bg-white/10">
              <Radar className="h-4.5 w-4.5" />
            </div>
            <div>
              <h2 className="text-sm font-semibold">
                {probeResult?.label ?? "尚未执行网络探测"}
              </h2>
              <p className="mt-0.5 text-xs opacity-80">
                当前通道：
                <span className="font-medium">{activeProfile?.name ?? "加载中..."}</span>
                {activeProfile && (
                  <span className="ml-2 font-mono opacity-80">{activeProfile.jw_base_url}</span>
                )}
              </p>
              {probeResult && (
                <div className="mt-2 flex flex-wrap gap-3 font-mono text-[11px] opacity-85">
                  <span>
                    教务：{probeResult.jw.ok ? `可达 (${probeResult.jw.status_code})` : probeResult.jw.error ?? "不可达"}
                    {probeResult.jw.latency_ms !== null ? ` · ${probeResult.jw.latency_ms}ms` : ""}
                  </span>
                  {probeResult.ids && (
                    <span>
                      IDS：{probeResult.ids.ok ? `可达 (${probeResult.ids.status_code})` : probeResult.ids.error ?? "不可达"}
                      {probeResult.ids.latency_ms !== null ? ` · ${probeResult.ids.latency_ms}ms` : ""}
                    </span>
                  )}
                  <span>路径：{probeResult.using_vpn_proxy ? "内置 VPN 隧道" : "隔离直连"}</span>
                </div>
              )}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            {!activeProfile?.is_mock && (
              <>
                <label
                  className={`inline-flex items-center gap-1.5 text-xs ${
                    credentialMeta?.saved
                      ? "cursor-pointer opacity-90"
                      : "cursor-not-allowed opacity-50"
                  }`}
                  title={
                    credentialMeta?.saved
                      ? "打开客户端后自动连接 VPN 并登录教务"
                      : "请先在下方保存加密凭据后再开启启动自动连接"
                  }
                >
                  <input
                    type="checkbox"
                    checked={autoConnectOnLaunch}
                    disabled={!credentialMeta?.saved}
                    onChange={(e) => onAutoConnectOnLaunchChange(e.target.checked)}
                    className="rounded border-slate-300"
                  />
                  启动自动连接
                </label>
                <button
                  type="button"
                  onClick={onQuickConnectAll}
                  disabled={quickConnecting || !canQuickConnect}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-55"
                >
                  {quickConnecting ? (
                    <Loader2 className="h-3.5 w-3.5 animate-spin" />
                  ) : (
                    <Zap className="h-3.5 w-3.5" />
                  )}
                  {activeProfile?.use_vpn ? "一键连 VPN + 登教务" : "一键登录教务"}
                </button>
              </>
            )}

            <button
              type="button"
              onClick={onProbe}
              disabled={probing}
              className="inline-flex items-center gap-1.5 rounded-xl bg-slate-900 px-3.5 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-60 dark:bg-white dark:text-slate-900 dark:hover:bg-slate-200"
            >
              {probing ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Activity className="h-3.5 w-3.5" />
              )}
              立即探测
            </button>
          </div>
        </div>

        {quickConnectStatus && (
          <div
            className={`mt-3 rounded-xl border px-3 py-2 text-xs ${
              quickConnectStatus.kind === "ok"
                ? "border-emerald-200 bg-emerald-50/90 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-200"
                : quickConnectStatus.kind === "err"
                  ? "border-rose-200 bg-rose-50/90 text-rose-800 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
                  : "border-blue-200 bg-blue-50/90 text-blue-800 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-200"
            }`}
          >
            {quickConnectStatus.text}
          </div>
        )}
      </section>

      <div className="grid gap-5 lg:grid-cols-2">
        <VpnPanel
          status={vpnStatus}
          username={sharedUsername}
          password={sharedPassword}
          credentialMeta={credentialMeta}
          rememberCredentials={rememberCredentials}
          onUsernameChange={onUsernameChange}
          onPasswordChange={onPasswordChange}
          onRememberCredentialsChange={onRememberCredentialsChange}
          onCredentialMetaChange={onCredentialMetaChange}
          onStatusChange={onVpnStatusChange}
          onConnected={onProbe}
        />

        <AuthPanel
          status={authStatus}
          activeProfile={activeProfile}
          sharedUsername={sharedUsername}
          sharedPassword={sharedPassword}
          credentialMeta={credentialMeta}
          rememberCredentials={rememberCredentials}
          onStatusChange={onAuthStatusChange}
          onCredentialMetaChange={onCredentialMetaChange}
        />
      </div>

      <LogTerminal events={events} sseConnected={sseConnected} onClear={onClearEvents} />
    </div>
  );
}
