import { useState } from "react";
import {
  CheckCircle2,
  Cookie,
  KeyRound,
  Loader2,
  LogOut,
  ShieldCheck,
  Sparkles,
} from "lucide-react";
import {
  activateEamsProfile,
  fetchCredentialMetadata,
  importCookie,
  loginWithPlaywright,
  logoutAuth,
  verifySession,
  type AuthStatus,
  type CredentialMetadata,
  type EndpointProfile,
} from "@/services/api";

interface AuthPanelProps {
  status: AuthStatus | null;
  activeProfile: EndpointProfile | null;
  sharedUsername: string;
  sharedPassword: string;
  credentialMeta: CredentialMetadata | null;
  rememberCredentials: boolean;
  onStatusChange: (status: AuthStatus) => void;
  onCredentialMetaChange?: (meta: CredentialMetadata) => void;
}

type AuthTab = "playwright" | "cookie";

export default function AuthPanel({
  status,
  activeProfile,
  sharedUsername,
  sharedPassword,
  credentialMeta,
  rememberCredentials,
  onStatusChange,
  onCredentialMetaChange,
}: AuthPanelProps) {
  const [tab, setTab] = useState<AuthTab>("playwright");
  const [reuseVpnCreds, setReuseVpnCreds] = useState(true);
  const [localUsername, setLocalUsername] = useState("");
  const [localPassword, setLocalPassword] = useState("");
  const [headless, setHeadless] = useState(true);
  const [rawCookie, setRawCookie] = useState("");
  const [profileIdInput, setProfileIdInput] = useState(activeProfile?.default_profile_id ?? "");
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ kind: "ok" | "warn" | "err"; text: string } | null>(
    null,
  );

  const effectiveUsername = reuseVpnCreds ? sharedUsername : localUsername;
  const effectivePassword = reuseVpnCreds ? sharedPassword : localPassword;

  const handlePlaywrightLogin = async (event: React.FormEvent) => {
    event.preventDefault();
    setFeedback(null);
    const canUseSaved = reuseVpnCreds && Boolean(credentialMeta?.saved);
    if (!canUseSaved && (!effectiveUsername.trim() || !effectivePassword)) {
      setFeedback({ kind: "warn", text: "请填写学号和密码（或先在左侧 VPN 面板输入并勾选复用）" });
      return;
    }
    setBusy(true);
    try {
      const res = await loginWithPlaywright({
        username: effectiveUsername.trim() || undefined,
        password: effectivePassword || undefined,
        headless,
        remember: reuseVpnCreds ? rememberCredentials : false,
      });
      if (res.status) {
        onStatusChange(res.status);
      }
      if (res.ok) {
        if (onCredentialMetaChange) {
          const meta = await fetchCredentialMetadata().catch(() => null);
          if (meta) onCredentialMetaChange(meta);
        }
        setFeedback({ kind: "ok", text: res.message });
      } else {
        setFeedback({
          kind: res.code === "CAPTCHA_REQUIRED" ? "warn" : "err",
          text: res.message,
        });
        if (res.code === "CAPTCHA_REQUIRED") {
          setHeadless(false);
        }
      }
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "登录请求失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleImportCookie = async (event: React.FormEvent) => {
    event.preventDefault();
    setFeedback(null);
    if (!rawCookie.trim()) {
      setFeedback({ kind: "warn", text: "请粘贴包含 JSESSIONID 的 Cookie 字符串" });
      return;
    }
    setBusy(true);
    try {
      const next = await importCookie({
        cookie: rawCookie.trim(),
        username: effectiveUsername.trim() || undefined,
      });
      onStatusChange(next);
      setRawCookie("");
      setFeedback({ kind: "ok", text: "Cookie 已导入内存，点击下方「验证会话」确认是否有效" });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "Cookie 导入失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleVerify = async () => {
    setFeedback(null);
    setBusy(true);
    try {
      const res = await verifySession();
      if (res.status) {
        onStatusChange(res.status);
      }
      setFeedback({
        kind: res.valid ? "ok" : "warn",
        text: res.message,
      });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "校验会话失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleActivateProfile = async () => {
    setFeedback(null);
    const pid = profileIdInput.trim() || activeProfile?.default_profile_id || "";
    if (!pid) {
      setFeedback({ kind: "warn", text: "请先输入选课轮次 profileId（例如 1776）" });
      return;
    }
    setBusy(true);
    try {
      const res = await activateEamsProfile(pid);
      if (res.status) {
        onStatusChange(res.status);
      }
      setFeedback({
        kind: res.ok ? "ok" : res.code === "RATE_LIMITED" ? "warn" : "err",
        text: res.message,
      });
    } catch (err) {
      setFeedback({ kind: "err", text: err instanceof Error ? err.message : "激活轮次失败" });
    } finally {
      setBusy(false);
    }
  };

  const handleLogout = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      const next = await logoutAuth();
      onStatusChange(next);
      setFeedback({ kind: "ok", text: "已清空内存会话" });
    } finally {
      setBusy(false);
    }
  };

  return (
    <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2.5">
          <div className="flex h-9 w-9 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-950/60 dark:text-blue-400">
            <KeyRound className="h-4.5 w-4.5" />
          </div>
          <div>
            <h2 className="text-sm font-semibold">统一身份认证（教务会话）</h2>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Playwright 内置浏览器自动登录 + 手动 Cookie 兜底
            </p>
          </div>
        </div>
        <span
          className={`inline-flex rounded-full border px-2.5 py-0.5 text-xs font-medium ${
            status?.valid
              ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
              : status?.authenticated
                ? "border-amber-200 bg-amber-50 text-amber-700 dark:border-amber-900 dark:bg-amber-950/60 dark:text-amber-300"
                : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
          }`}
        >
          {status?.valid ? "会话有效" : status?.authenticated ? "待验证" : "未登录"}
        </span>
      </div>

      <div className="mt-4 flex rounded-xl bg-slate-100 p-1 text-xs font-medium dark:bg-slate-950">
        <button
          type="button"
          onClick={() => setTab("playwright")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-1.5 transition ${
            tab === "playwright"
              ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
              : "text-slate-500 hover:text-slate-700 dark:text-slate-400"
          }`}
        >
          <Sparkles className="h-3.5 w-3.5" />
          Playwright 登录
        </button>
        <button
          type="button"
          onClick={() => setTab("cookie")}
          className={`flex flex-1 items-center justify-center gap-1.5 rounded-lg py-1.5 transition ${
            tab === "cookie"
              ? "bg-white text-slate-900 shadow-xs dark:bg-slate-800 dark:text-slate-100"
              : "text-slate-500 hover:text-slate-700 dark:text-slate-400"
          }`}
        >
          <Cookie className="h-3.5 w-3.5" />
          手动 Cookie 兜底
        </button>
      </div>

      {tab === "playwright" ? (
        <form onSubmit={handlePlaywrightLogin} className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2 text-xs text-slate-600 dark:text-slate-400">
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={reuseVpnCreds}
                onChange={(e) => setReuseVpnCreds(e.target.checked)}
                className="rounded border-slate-300"
              />
              复用左侧 VPN 学号密码 / 本机加密凭据
            </label>
            <label className="inline-flex cursor-pointer items-center gap-1.5">
              <input
                type="checkbox"
                checked={!headless}
                onChange={(e) => setHeadless(!e.target.checked)}
                className="rounded border-slate-300"
              />
              可见窗口（用于手动过验证码）
            </label>
          </div>

          {!reuseVpnCreds && (
            <div className="grid gap-2.5 sm:grid-cols-2">
              <input
                type="text"
                value={localUsername}
                onChange={(e) => setLocalUsername(e.target.value)}
                placeholder="学号"
                className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
              />
              <input
                type="password"
                value={localPassword}
                onChange={(e) => setLocalPassword(e.target.value)}
                placeholder="密码"
                className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
              />
            </div>
          )}

          <button
            type="submit"
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-blue-600 px-4 py-2 text-xs font-semibold text-white transition hover:bg-blue-700 disabled:opacity-50"
          >
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <KeyRound className="h-3.5 w-3.5" />}
            启动 {headless ? "无头" : "可见"} Chromium 登录教务系统
          </button>
        </form>
      ) : (
        <form onSubmit={handleImportCookie} className="mt-3 space-y-2.5">
          <textarea
            value={rawCookie}
            onChange={(e) => setRawCookie(e.target.value)}
            rows={3}
            placeholder="粘贴浏览器抓到的 Cookie，例如：JSESSIONID=xxxx; SERVERNAME=jw1"
            className="w-full rounded-xl border border-slate-200 bg-slate-50 p-2.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <button
            type="submit"
            disabled={busy}
            className="inline-flex w-full items-center justify-center gap-1.5 rounded-xl bg-slate-900 px-4 py-2 text-xs font-semibold text-white transition hover:bg-slate-800 disabled:opacity-50 dark:bg-slate-100 dark:text-slate-900 dark:hover:bg-white"
          >
            {busy ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Cookie className="h-3.5 w-3.5" />}
            导入 Cookie 到内存
          </button>
        </form>
      )}

      {feedback && (
        <div
          className={`mt-3 rounded-xl border px-3 py-2 text-xs ${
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

      <div className="mt-4 space-y-2.5 border-t border-slate-200/80 pt-3.5 dark:border-slate-800">
        {status?.authenticated ? (
          <>
            <div className="flex flex-wrap gap-1.5">
              {Object.entries(status.masked_cookies).map(([name, val]) => (
                <span
                  key={name}
                  className="inline-flex items-center gap-1 rounded-md border border-slate-200 bg-slate-50 px-2 py-0.5 font-mono text-[11px] dark:border-slate-700 dark:bg-slate-950"
                >
                  <span className="font-semibold text-slate-700 dark:text-slate-200">{name}</span>
                  <span className="text-slate-400">={val}</span>
                </span>
              ))}
            </div>

            {status.activated_profiles.length > 0 && (
              <div className="flex flex-wrap items-center gap-1.5 text-[11px] text-emerald-700 dark:text-emerald-300">
                <CheckCircle2 className="h-3.5 w-3.5" />
                已激活轮次：{status.activated_profiles.join(", ")}
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2">
              <button
                type="button"
                onClick={() => void handleVerify()}
                disabled={busy}
                className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              >
                <ShieldCheck className="h-3.5 w-3.5" />
                验证会话
              </button>

              <div className="flex flex-1 items-center gap-1.5 min-w-[180px]">
                <input
                  type="text"
                  value={profileIdInput}
                  onChange={(e) => setProfileIdInput(e.target.value)}
                  placeholder="profileId (如 1776)"
                  className="w-full rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1.5 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
                />
                <button
                  type="button"
                  onClick={() => void handleActivateProfile()}
                  disabled={busy}
                  className="shrink-0 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1.5 text-xs font-medium text-blue-700 hover:bg-blue-100 disabled:opacity-50 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300 dark:hover:bg-blue-900/60"
                >
                  测试激活
                </button>
              </div>

              <button
                type="button"
                onClick={() => void handleLogout()}
                disabled={busy}
                className="inline-flex items-center gap-1 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300 dark:hover:bg-rose-900/60"
              >
                <LogOut className="h-3.5 w-3.5" />
                退出
              </button>
            </div>
          </>
        ) : (
          <p className="text-xs text-slate-500 dark:text-slate-400">
            提示：当前尚未保存教务 Cookie。凭证与 Cookie 均仅保存在本地后端内存中，关闭服务即销毁。
          </p>
        )}
      </div>
    </section>
  );
}
