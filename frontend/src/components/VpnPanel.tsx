import { useState } from "react";
import {
  AlertTriangle,
  ChevronDown,
  ChevronUp,
  Eye,
  EyeOff,
  Loader2,
  Play,
  ShieldCheck,
  Square,
  Trash2,
  Waypoints,
} from "lucide-react";
import {
  clearCredentials,
  fetchCredentialMetadata,
  fetchVpnStatus,
  startVpn,
  stopVpn,
  type CredentialMetadata,
  type VpnStatus,
} from "@/services/api";

interface VpnPanelProps {
  status: VpnStatus | null;
  username: string;
  password: string;
  credentialMeta: CredentialMetadata | null;
  rememberCredentials: boolean;
  onUsernameChange: (value: string) => void;
  onPasswordChange: (value: string) => void;
  onRememberCredentialsChange: (value: boolean) => void;
  onCredentialMetaChange: (meta: CredentialMetadata) => void;
  onStatusChange: (status: VpnStatus) => void;
  onConnected?: () => void;
}

export default function VpnPanel({
  status,
  username,
  password,
  credentialMeta,
  rememberCredentials,
  onUsernameChange,
  onPasswordChange,
  onRememberCredentialsChange,
  onCredentialMetaChange,
  onStatusChange,
  onConnected,
}: VpnPanelProps) {
  const [showPassword, setShowPassword] = useState(false);
  const [showAdvanced, setShowAdvanced] = useState(false);
  const [server, setServer] = useState("https://vpn.shiep.edu.cn");
  const [bindPort, setBindPort] = useState("18080");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const isRunning =
    status?.state === "connected" ||
    status?.state === "starting" ||
    status?.state === "stopping";

  const handleStart = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    const hasSaved = Boolean(credentialMeta?.saved);
    if (!hasSaved && (!username.trim() || !password)) {
      setError("请输入学号和密码");
      return;
    }
    setBusy(true);
    try {
      const next = await startVpn({
        username: username.trim() || undefined,
        password: password || undefined,
        server: server.trim() || undefined,
        bind_port: Number(bindPort) || undefined,
        remember: rememberCredentials,
      });
      onStatusChange(next);
      if (next.state === "connected") {
        const meta = await fetchCredentialMetadata().catch(() => null);
        if (meta) onCredentialMetaChange(meta);
        onConnected?.();
      } else if (next.last_error) {
        setError(next.last_error);
      }
    } catch (err) {
      setError(err instanceof Error ? err.message : "启动 VPN 失败");
      void fetchVpnStatus().then(onStatusChange).catch(() => {});
    } finally {
      setBusy(false);
    }
  };

  const handleForgetCredentials = async () => {
    if (!window.confirm("确定清除本机已加密保存的学号和密码吗？")) return;
    setError(null);
    setBusy(true);
    try {
      const meta = await clearCredentials();
      onCredentialMetaChange(meta);
      onPasswordChange("");
    } catch (err) {
      setError(err instanceof Error ? err.message : "清除凭据失败");
    } finally {
      setBusy(false);
    }
  };

  const handleStop = async () => {
    setError(null);
    setBusy(true);
    try {
      const next = await stopVpn();
      onStatusChange(next);
    } catch (err) {
      setError(err instanceof Error ? err.message : "停止 VPN 失败");
    } finally {
      setBusy(false);
    }
  };

  const pillClass =
    status?.state === "connected"
      ? "bg-emerald-50 text-emerald-700 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-900"
      : status?.state === "error"
        ? "bg-rose-50 text-rose-700 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-900"
        : status?.state === "starting"
          ? "bg-blue-50 text-blue-700 border-blue-200 dark:bg-blue-950/60 dark:text-blue-300 dark:border-blue-900"
          : "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700";

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-50 text-indigo-600 dark:bg-indigo-950/60 dark:text-indigo-400">
            <Waypoints className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="text-sm font-semibold">内置校园网 VPN（SHIEP-Pipeline）</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              独立 SOCKS5 隧道，不接管系统代理，兼容 FlClash
            </p>
          </div>
        </div>
        <span className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${pillClass}`}>
          {status?.state === "connected"
            ? "已连接"
            : status?.state === "starting"
              ? "连接中..."
              : status?.state === "stopping"
                ? "停止中..."
                : status?.state === "error"
                  ? "连接异常"
                  : "未连接"}
        </span>
      </div>

      {status && !status.binary_found && (
        <div className="mt-4 flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>
            未找到 <code>backend/bin/SHIEP-Pipeline.exe</code>，请参考{" "}
            <code>backend/bin/README.md</code> 放置可执行文件。
          </span>
        </div>
      )}

      {status?.fake_ip_warning && (
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-xs text-amber-800 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>{status.fake_ip_warning}</span>
        </div>
      )}

      {status?.password_mode === "cli_legacy" && (
        <div className="mt-3 flex items-start gap-2 rounded-xl border border-amber-200 bg-amber-50/80 px-3.5 py-2.5 text-xs text-amber-800 dark:border-amber-900/70 dark:bg-amber-950/40 dark:text-amber-300">
          <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
          <span>
            当前内核为旧版，密码需通过参数传入（后端不会记录日志）。建议日后从 SHIEP-Pipeline
            新 Release 升级以启用环境变量传参。
          </span>
        </div>
      )}

      <form onSubmit={handleStart} className="mt-4 space-y-3">
        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              学号
            </label>
            <input
              type="text"
              value={username}
              onChange={(e) => onUsernameChange(e.target.value)}
              disabled={busy || isRunning}
              placeholder="统一身份认证学号"
              autoComplete="off"
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition focus:border-blue-500 focus:bg-white disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900"
            />
          </div>
          <div>
            <label className="mb-1 block text-xs font-medium text-slate-600 dark:text-slate-400">
              {credentialMeta?.saved ? "密码（本机已加密保存）" : "密码（仅内存或系统加密）"}
            </label>
            <div className="relative">
              <input
                type={showPassword ? "text" : "password"}
                value={password}
                onChange={(e) => onPasswordChange(e.target.value)}
                disabled={busy || isRunning}
                placeholder={
                  credentialMeta?.saved && !password
                    ? "已使用本机加密凭据（留空直接连，输入可覆盖）"
                    : "与统一身份认证一致"
                }
                autoComplete="off"
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-2 pr-9 pl-3 text-sm text-slate-900 placeholder:text-slate-400 outline-none transition focus:border-blue-500 focus:bg-white disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900"
              />
              <button
                type="button"
                onClick={() => setShowPassword((prev) => !prev)}
                className="absolute inset-y-0 right-2 flex items-center text-slate-400 hover:text-slate-600 dark:hover:text-slate-200"
                aria-label="切换密码可见性"
              >
                {showPassword ? <EyeOff className="h-4 w-4" /> : <Eye className="h-4 w-4" />}
              </button>
            </div>
          </div>
        </div>

        {credentialMeta?.supported !== false && (
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={rememberCredentials}
                onChange={(e) => onRememberCredentialsChange(e.target.checked)}
                disabled={busy}
                className="rounded border-slate-300"
              />
              记住账号密码（Windows 系统加密）
            </label>
            {credentialMeta?.saved && (
              <div className="flex items-center gap-2">
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-200 bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300">
                  <ShieldCheck className="h-3 w-3" />
                  已加密保存
                </span>
                <button
                  type="button"
                  onClick={() => void handleForgetCredentials()}
                  disabled={busy}
                  className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2 py-0.5 text-[11px] font-medium text-rose-700 transition hover:bg-rose-100 disabled:opacity-50 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300 dark:hover:bg-rose-900/60"
                >
                  <Trash2 className="h-3 w-3" />
                  忘记凭据
                </button>
              </div>
            )}
          </div>
        )}

        <button
          type="button"
          onClick={() => setShowAdvanced((prev) => !prev)}
          className="inline-flex items-center gap-1 text-xs font-medium text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
        >
          {showAdvanced ? <ChevronUp className="h-3.5 w-3.5" /> : <ChevronDown className="h-3.5 w-3.5" />}
          高级设置（网关地址 / 本地端口）
        </button>

        {showAdvanced && (
          <div className="grid gap-3 rounded-xl border border-slate-200/80 bg-slate-50/70 p-3 sm:grid-cols-3 dark:border-slate-800 dark:bg-slate-950/60">
            <div className="sm:col-span-2">
              <label className="mb-1 block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                VPN 网关地址
              </label>
              <input
                type="text"
                value={server}
                onChange={(e) => setServer(e.target.value)}
                disabled={busy || isRunning}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:focus:bg-slate-900"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] font-medium text-slate-500 dark:text-slate-400">
                首选 SOCKS5 端口
              </label>
              <input
                type="number"
                min={1024}
                max={65535}
                value={bindPort}
                onChange={(e) => setBindPort(e.target.value)}
                disabled={busy || isRunning}
                className="w-full rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 font-mono text-xs text-slate-900 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:focus:bg-slate-900"
              />
            </div>
          </div>
        )}

        {(error || status?.last_error) && (
          <div className="rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
            {error ?? status?.last_error}
          </div>
        )}

        <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
          <div className="space-y-0.5 font-mono text-[11px] text-slate-500 dark:text-slate-400">
            <div>
              监听地址：
              <span className="text-slate-800 dark:text-slate-200">
                {status?.socks_url ?? `socks5h://127.0.0.1:${status?.bind_port ?? 18080}（未启动）`}
              </span>
            </div>
            {status?.pid && <div>子进程 PID：{status.pid}</div>}
          </div>

          {!isRunning ? (
            <button
              type="submit"
              disabled={busy || (status !== null && !status.binary_found)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-indigo-700 disabled:opacity-50"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Play className="h-3.5 w-3.5" />}
              启动内置 VPN
            </button>
          ) : (
            <button
              type="button"
              onClick={() => void handleStop()}
              disabled={busy}
              className="inline-flex items-center gap-1.5 rounded-xl bg-rose-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-rose-700 disabled:opacity-50"
            >
              {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Square className="h-3.5 w-3.5" />}
              断开 VPN
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
