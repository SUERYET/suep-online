import { createElement, useCallback, useEffect, useRef, useState } from "react";
import {
  ArrowLeft,
  ArrowRight,
  Copy,
  ExternalLink,
  Globe,
  KeyRound,
  Monitor,
  Plus,
  RefreshCw,
  RotateCcw,
  Settings2,
  ShieldCheck,
  X,
} from "lucide-react";
import type { AuthStatus, VpnStatus } from "@/services/api";

interface CampusBrowserPageProps {
  vpnStatus: VpnStatus | null;
  authStatus: AuthStatus | null;
}

interface BookmarkItem {
  id: string;
  label: string;
  url: string;
}

const BOOKMARKS_STORAGE_KEY = "suep-campus-bookmarks-v1";

const DEFAULT_BOOKMARKS: BookmarkItem[] = [
  { id: "eams-home", label: "教务首页", url: "http://jw.shiep.edu.cn/eams/home.action" },
  { id: "eams-elect", label: "选课入口", url: "http://jw.shiep.edu.cn/eams/stdElectCourse.action" },
  {
    id: "eams-grades",
    label: "我的成绩",
    url: "http://jw.shiep.edu.cn/eams/teach/grade/course/person.action",
  },
  { id: "eams-plan", label: "培养计划", url: "http://jw.shiep.edu.cn/eams/myPlanCompl.action" },
  { id: "eams-exam", label: "考试安排", url: "http://jw.shiep.edu.cn/eams/stdExamTable.action" },
  { id: "jwc", label: "教务处官网", url: "https://jwc.shiep.edu.cn" },
  { id: "ids", label: "统一身份认证", url: "https://ids.shiep.edu.cn/authserver/login" },
  { id: "shiep", label: "上电官网", url: "https://www.shiep.edu.cn" },
  { id: "lib", label: "图书馆", url: "https://lib.shiep.edu.cn" },
];

function loadSavedBookmarks(): BookmarkItem[] {
  try {
    const raw = window.localStorage.getItem(BOOKMARKS_STORAGE_KEY);
    if (!raw) return DEFAULT_BOOKMARKS;
    const parsed = JSON.parse(raw) as unknown;
    if (!Array.isArray(parsed) || parsed.length === 0) return DEFAULT_BOOKMARKS;
    const valid = parsed.filter(
      (item): item is BookmarkItem =>
        Boolean(item) &&
        typeof item === "object" &&
        typeof (item as BookmarkItem).id === "string" &&
        typeof (item as BookmarkItem).label === "string" &&
        typeof (item as BookmarkItem).url === "string" &&
        (item as BookmarkItem).label.trim().length > 0 &&
        (item as BookmarkItem).url.trim().length > 0,
    );
    return valid.length > 0 ? valid : DEFAULT_BOOKMARKS;
  } catch {
    return DEFAULT_BOOKMARKS;
  }
}

function normalizeUrl(raw: string): string {
  const trimmed = raw.trim();
  if (!trimmed) return "";
  if (trimmed.startsWith("http://") || trimmed.startsWith("https://")) {
    return trimmed;
  }
  return trimmed.startsWith("jw.shiep.edu.cn") ? `http://${trimmed}` : `https://${trimmed}`;
}

type WebviewNavigateEvent = Event & { url?: string };

type ElectronWebviewElement = HTMLElement & {
  src: string;
  canGoBack?: () => boolean;
  canGoForward?: () => boolean;
  goBack?: () => void;
  goForward?: () => void;
  reload?: () => void;
  loadURL?: (url: string) => void;
};

export default function CampusBrowserPage({ vpnStatus, authStatus }: CampusBrowserPageProps) {
  const isElectron = Boolean(window.suepDesktop?.isElectron);
  const initialUrlRef = useRef(DEFAULT_BOOKMARKS[0].url);
  const [bookmarks, setBookmarks] = useState<BookmarkItem[]>(() => loadSavedBookmarks());
  const [showAddBookmark, setShowAddBookmark] = useState(false);
  const [manageMode, setManageMode] = useState(false);
  const [newLabel, setNewLabel] = useState("");
  const [newUrl, setNewUrl] = useState("");
  const [urlInput, setUrlInput] = useState(DEFAULT_BOOKMARKS[0].url);
  const [currentUrl, setCurrentUrl] = useState(DEFAULT_BOOKMARKS[0].url);
  const [copied, setCopied] = useState(false);
  const [syncing, setSyncing] = useState(false);
  const [syncMessage, setSyncMessage] = useState<string | null>(null);
  const [readyToLoad, setReadyToLoad] = useState(!isElectron);
  const webviewRef = useRef<ElectronWebviewElement | null>(null);
  const lastAuthAtRef = useRef<string | null | undefined>(undefined);

  useEffect(() => {
    try {
      window.localStorage.setItem(BOOKMARKS_STORAGE_KEY, JSON.stringify(bookmarks));
    } catch {
      // Ignore storage errors
    }
  }, [bookmarks]);

  useEffect(() => {
    if (!isElectron || !window.suepDesktop) return;
    void window.suepDesktop.setCampusProxy(vpnStatus?.socks_url ?? null);
  }, [isElectron, vpnStatus?.socks_url]);

  const syncSession = useCallback(
    async (reloadAfter = true) => {
      if (!isElectron || !window.suepDesktop?.syncCampusSession) return;
      setSyncing(true);
      try {
        await window.suepDesktop.setCampusProxy(vpnStatus?.socks_url ?? null);
        const res = await window.suepDesktop.syncCampusSession();
        if (res.ok && res.written > 0) {
          setSyncMessage(`已同步登录态（${res.written} 项 Cookie）`);
          if (reloadAfter && webviewRef.current?.reload) {
            webviewRef.current.reload();
          }
        } else if (res.ok) {
          setSyncMessage("后端暂无可同步的登录 Cookie");
        } else {
          setSyncMessage(res.error ? `同步失败：${res.error}` : "同步登录态失败");
        }
      } catch (err) {
        setSyncMessage(err instanceof Error ? `同步失败：${err.message}` : "同步登录态失败");
      } finally {
        setSyncing(false);
        setReadyToLoad(true);
      }
    },
    [isElectron, vpnStatus?.socks_url],
  );

  useEffect(() => {
    if (!syncMessage) return;
    const timer = window.setTimeout(() => setSyncMessage(null), 3500);
    return () => window.clearTimeout(timer);
  }, [syncMessage]);

  useEffect(() => {
    if (!isElectron) return;
    const currentAuthKey = authStatus?.authenticated_at ?? null;
    if (lastAuthAtRef.current === currentAuthKey) return;
    const isFirstMount = lastAuthAtRef.current === undefined;
    lastAuthAtRef.current = currentAuthKey;
    void syncSession(!isFirstMount);
  }, [authStatus?.authenticated_at, isElectron, syncSession]);

  useEffect(() => {
    if (!isElectron || !readyToLoad) return;
    const el = webviewRef.current;
    if (!el) return;

    const handleNavigate = (event: WebviewNavigateEvent) => {
      const nextUrl = event.url;
      if (typeof nextUrl === "string" && nextUrl) {
        setUrlInput(nextUrl);
        setCurrentUrl(nextUrl);
      }
    };

    el.addEventListener("did-navigate", handleNavigate);
    el.addEventListener("did-navigate-in-page", handleNavigate);
    return () => {
      el.removeEventListener("did-navigate", handleNavigate);
      el.removeEventListener("did-navigate-in-page", handleNavigate);
    };
  }, [isElectron, readyToLoad]);

  const navigate = (target: string) => {
    const next = normalizeUrl(target);
    if (!next) return;
    setUrlInput(next);
    setCurrentUrl(next);
    if (webviewRef.current?.loadURL) {
      webviewRef.current.loadURL(next);
    }
  };

  const handleOpenAddBookmark = () => {
    setShowAddBookmark((prev) => {
      const next = !prev;
      if (next) {
        setNewUrl(currentUrl);
        setNewLabel("");
      }
      return next;
    });
  };

  const handleAddBookmark = () => {
    const cleanLabel = newLabel.trim();
    const cleanUrl = normalizeUrl(newUrl);
    if (!cleanLabel || !cleanUrl) {
      setSyncMessage("请填写书签名称和有效网址");
      return;
    }
    const id = `custom-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    setBookmarks((prev) => [...prev, { id, label: cleanLabel, url: cleanUrl }]);
    setNewLabel("");
    setNewUrl("");
    setShowAddBookmark(false);
    setSyncMessage(`已添加书签「${cleanLabel}」`);
  };

  const handleRemoveBookmark = (id: string) => {
    setBookmarks((prev) => prev.filter((item) => item.id !== id));
  };

  const handleResetBookmarks = () => {
    setBookmarks(DEFAULT_BOOKMARKS);
    setManageMode(false);
    setSyncMessage("已恢复默认校园书签");
  };

  const handleCopyProxy = async () => {
    const addr = `127.0.0.1:${vpnStatus?.bind_port ?? 18080}`;
    try {
      await navigator.clipboard.writeText(addr);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 1800);
    } catch {
      // Ignore clipboard failure
    }
  };

  if (!isElectron) {
    return (
      <div className="space-y-5">
        <section className="rounded-2xl border border-indigo-200 bg-indigo-50/60 p-6 dark:border-indigo-900 dark:bg-indigo-950/30">
          <div className="flex items-start gap-3">
            <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-xl bg-indigo-600 text-white">
              <Monitor className="h-5 w-5" />
            </div>
            <div>
              <h2 className="text-base font-semibold">内置校园网浏览器（Electron 桌面端专属）</h2>
              <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                普通网页受浏览器安全沙箱限制，无法把 <code>&lt;iframe&gt;</code> 流量单独路由到本机 SOCKS5 代理。
                在根目录运行下方命令即可启动 <strong>Electron 桌面客户端</strong>，直接在应用内通过{" "}
                <code>session.setProxy()</code> 顺畅浏览任意 <code>shiep.edu.cn</code> 校内站点，且不影响 FlClash 与系统网络：
              </p>
              <pre className="mt-3 overflow-x-auto rounded-xl bg-slate-950 px-4 py-3 font-mono text-xs text-emerald-300">
                .\desktop.ps1
              </pre>
            </div>
          </div>
        </section>

        <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4.5 w-4.5 text-emerald-600 dark:text-emerald-400" />
            <h3 className="text-sm font-semibold">或者在日常浏览器搭配 ZeroOmega 使用</h3>
          </div>
          <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            如果你暂时想继续用 Chrome / Edge，可以在 ZeroOmega 插件里新建 SOCKS5 情景模式指向下方地址：
          </p>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <code className="rounded-lg border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100">
              127.0.0.1:{vpnStatus?.bind_port ?? 18080}
            </code>
            <button
              type="button"
              onClick={() => void handleCopyProxy()}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <Copy className="h-3.5 w-3.5" />
              {copied ? "已复制" : "复制代理地址"}
            </button>
          </div>
        </section>
      </div>
    );
  }

  return (
    <div className="flex h-[calc(100vh-8.5rem)] flex-col gap-3">
      <section className="rounded-2xl border border-slate-200 bg-white p-3 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex flex-wrap items-center gap-2">
          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => webviewRef.current?.goBack?.()}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              title="后退"
            >
              <ArrowLeft className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => webviewRef.current?.goForward?.()}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              title="前进"
            >
              <ArrowRight className="h-4 w-4" />
            </button>
            <button
              type="button"
              onClick={() => webviewRef.current?.reload?.()}
              className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
              title="刷新"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              navigate(urlInput);
            }}
            className="flex min-w-[240px] flex-1 items-center gap-2"
          >
            <input
              type="text"
              value={urlInput}
              onChange={(e) => setUrlInput(e.target.value)}
              className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-900 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:focus:border-blue-400 dark:focus:bg-slate-900"
            />
            <button
              type="submit"
              className="shrink-0 rounded-xl bg-blue-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-700 dark:hover:bg-blue-500"
            >
              前往
            </button>
          </form>

          <button
            type="button"
            onClick={() => void syncSession(true)}
            disabled={syncing}
            className="inline-flex items-center gap-1 rounded-xl border border-emerald-200 bg-emerald-50 px-2.5 py-1.5 text-xs font-medium text-emerald-700 hover:bg-emerald-100 disabled:opacity-50 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300 dark:hover:bg-emerald-900/60"
            title="从后端同步统一身份认证登录态到内置浏览器"
          >
            <KeyRound className={`h-3.5 w-3.5 ${syncing ? "animate-pulse" : ""}`} />
            {syncing ? "同步中..." : "同步登录态"}
          </button>

          <button
            type="button"
            onClick={() => void window.suepDesktop?.openCampusWindow(currentUrl)}
            className="inline-flex items-center gap-1 rounded-xl border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            title="在独立校园网窗口打开"
          >
            <ExternalLink className="h-3.5 w-3.5" />
            独立窗口
          </button>

          <span
            className={`inline-flex items-center gap-1 rounded-full border px-2.5 py-1 text-[11px] font-medium ${
              vpnStatus?.state === "connected"
                ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/60 dark:text-emerald-300"
                : "border-slate-200 bg-slate-100 text-slate-600 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
            }`}
          >
            <Globe className="h-3 w-3" />
            {vpnStatus?.state === "connected" ? `VPN 代理 :${vpnStatus.bind_port}` : "隔离直连"}
          </span>
        </div>

        <div className="mt-2 flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {bookmarks.map((bm) => (
              <span
                key={bm.id}
                className="inline-flex items-center overflow-hidden rounded-lg border border-slate-200 bg-slate-50 text-[11px] text-slate-600 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-300"
              >
                <button
                  type="button"
                  onClick={() => navigate(bm.url)}
                  title={bm.url}
                  className="px-2 py-0.5 hover:bg-slate-100 dark:hover:bg-slate-800"
                >
                  {bm.label}
                </button>
                {manageMode && (
                  <button
                    type="button"
                    onClick={() => handleRemoveBookmark(bm.id)}
                    title={`删除「${bm.label}」`}
                    className="border-l border-slate-200 px-1 py-0.5 text-slate-400 hover:bg-rose-50 hover:text-rose-600 dark:border-slate-700 dark:hover:bg-rose-950/60 dark:hover:text-rose-300"
                  >
                    <X className="h-3 w-3" />
                  </button>
                )}
              </span>
            ))}

            <button
              type="button"
              onClick={handleOpenAddBookmark}
              className="inline-flex items-center gap-0.5 rounded-lg border border-dashed border-slate-300 bg-white px-2 py-0.5 text-[11px] text-slate-500 hover:border-blue-400 hover:text-blue-600 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 dark:hover:border-blue-600 dark:hover:bg-slate-800 dark:hover:text-blue-300"
            >
              <Plus className="h-3 w-3" />
              添加书签
            </button>

            <button
              type="button"
              onClick={() => setManageMode((prev) => !prev)}
              className={`inline-flex items-center gap-0.5 rounded-lg border px-2 py-0.5 text-[11px] transition ${
                manageMode
                  ? "border-blue-300 bg-blue-50 text-blue-700 dark:border-blue-800 dark:bg-blue-950/60 dark:text-blue-300"
                  : "border-slate-200 bg-white text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 dark:hover:bg-slate-800"
              }`}
            >
              <Settings2 className="h-3 w-3" />
              {manageMode ? "完成" : "管理"}
            </button>

            {manageMode && (
              <button
                type="button"
                onClick={handleResetBookmarks}
                className="inline-flex items-center gap-0.5 rounded-lg border border-slate-200 bg-white px-2 py-0.5 text-[11px] text-slate-500 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-400 dark:hover:bg-slate-800"
              >
                <RotateCcw className="h-3 w-3" />
                恢复默认
              </button>
            )}
          </div>
          {syncMessage && (
            <span className="rounded-lg bg-emerald-50 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:bg-emerald-950/60 dark:text-emerald-300">
              {syncMessage}
            </span>
          )}
        </div>

        {showAddBookmark && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              handleAddBookmark();
            }}
            className="mt-2 flex flex-wrap items-center gap-2 rounded-xl border border-slate-200/80 bg-slate-50/70 p-2 dark:border-slate-800 dark:bg-slate-950/50"
          >
            <input
              type="text"
              value={newLabel}
              onChange={(e) => setNewLabel(e.target.value)}
              placeholder="书签名称（如 电费充值）"
              className="w-40 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900"
            />
            <input
              type="text"
              value={newUrl}
              onChange={(e) => setNewUrl(e.target.value)}
              placeholder="网址（如 https://jwc.shiep.edu.cn）"
              className="min-w-[200px] flex-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:border-blue-400 dark:focus:bg-slate-900"
            />
            <button
              type="submit"
              className="rounded-lg bg-blue-600 px-3 py-1 text-xs font-semibold text-white hover:bg-blue-700 dark:hover:bg-blue-500"
            >
              保存
            </button>
            <button
              type="button"
              onClick={() => setShowAddBookmark(false)}
              className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs text-slate-600 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300 dark:hover:bg-slate-700"
            >
              取消
            </button>
          </form>
        )}
      </section>

      <div className="flex-1 overflow-hidden rounded-2xl border border-slate-200 bg-white dark:border-slate-800">
        {readyToLoad ? (
          createElement("webview", {
            ref: webviewRef,
            src: initialUrlRef.current,
            partition: "persist:campus",
            style: { width: "100%", height: "100%", border: "0", backgroundColor: "#ffffff" },
          })
        ) : (
          <div className="flex h-full items-center justify-center bg-white text-xs text-slate-500">
            正在同步代理与教务登录态...
          </div>
        )}
      </div>
    </div>
  );
}
