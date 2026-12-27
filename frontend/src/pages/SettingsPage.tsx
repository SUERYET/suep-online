import { useEffect, useState } from "react";
import { BellRing, Check, Loader2, Plus, Send, ShieldCheck, Trash2 } from "lucide-react";
import {
  activateProfile,
  createProfile,
  deleteProfile,
  fetchAppSettings,
  testWebhook,
  updateAppSettings,
  updateProfile,
  type EndpointProfile,
} from "@/services/api";

interface SettingsPageProps {
  profiles: EndpointProfile[];
  onProfilesChanged: () => Promise<void>;
}

const ISOLATION_RULES = [
  {
    title: "1. 独立本地回环端口",
    desc: "前端 15173、后端 18000、VPN SOCKS5 18080（占用自动递增），避开 FlClash 默认 7890。",
  },
  {
    title: "2. 清理 VPN 子进程代理变量",
    desc: "拉起 SHIEP-Pipeline.exe 时剥离 HTTP_PROXY / HTTPS_PROXY / ALL_PROXY 并强制 NO_PROXY=*。",
  },
  {
    title: "3. 后端 HTTP 客户端忽略环境代理",
    desc: "所有 aiohttp 会话统一设置 trust_env=False，仅在勾选启用 VPN 时走 socks5h://127.0.0.1:18080。",
  },
  {
    title: "4. 内置浏览器显式隔离",
    desc: "Playwright 直连模式附加 --no-proxy-server；VPN 模式显式指定 socks5:// 本地隧道。",
  },
];

export default function SettingsPage({ profiles, onProfilesChanged }: SettingsPageProps) {
  const [busyId, setBusyId] = useState<number | null>(null);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [editingProfileId, setEditingProfileId] = useState<Record<number, string>>({});

  const [newKey, setNewKey] = useState("");
  const [newName, setNewName] = useState("");
  const [newJwUrl, setNewJwUrl] = useState("https://");
  const [newIdsUrl, setNewIdsUrl] = useState("https://ids.shiep.edu.cn/authserver/login");
  const [newDefaultPid, setNewDefaultPid] = useState("");
  const [newUseVpn, setNewUseVpn] = useState(false);

  const [webhookEnabled, setWebhookEnabled] = useState(false);
  const [webhookUrl, setWebhookUrl] = useState("");
  const [defaultIntervalMs, setDefaultIntervalMs] = useState("1200");
  const [defaultJitterMs, setDefaultJitterMs] = useState("300");
  const [savingSettings, setSavingSettings] = useState(false);
  const [testingWebhook, setTestingWebhook] = useState(false);
  const [settingsMsg, setSettingsMsg] = useState<{ ok: boolean; text: string } | null>(null);

  useEffect(() => {
    void fetchAppSettings()
      .then((s) => {
        setWebhookEnabled(s.webhook_enabled);
        setWebhookUrl(s.webhook_url);
        setDefaultIntervalMs(String(s.default_interval_ms));
        setDefaultJitterMs(String(s.default_jitter_ms));
      })
      .catch(() => {});
  }, []);

  const handleSaveSettings = async (event: React.FormEvent) => {
    event.preventDefault();
    setSavingSettings(true);
    setSettingsMsg(null);
    try {
      const updated = await updateAppSettings({
        webhook_enabled: webhookEnabled,
        webhook_url: webhookUrl.trim(),
        default_interval_ms: Number(defaultIntervalMs) || 1200,
        default_jitter_ms: Number(defaultJitterMs) || 300,
      });
      setWebhookEnabled(updated.webhook_enabled);
      setWebhookUrl(updated.webhook_url);
      setDefaultIntervalMs(String(updated.default_interval_ms));
      setDefaultJitterMs(String(updated.default_jitter_ms));
      setSettingsMsg({ ok: true, text: "已保存通知与默认策略设置" });
    } catch (err) {
      setSettingsMsg({ ok: false, text: err instanceof Error ? err.message : "保存失败" });
    } finally {
      setSavingSettings(false);
    }
  };

  const handleTestWebhook = async () => {
    setTestingWebhook(true);
    setSettingsMsg(null);
    try {
      const res = await testWebhook(webhookUrl.trim());
      setSettingsMsg({ ok: res.ok, text: res.message });
    } catch (err) {
      setSettingsMsg({ ok: false, text: err instanceof Error ? err.message : "发送测试失败" });
    } finally {
      setTestingWebhook(false);
    }
  };

  const handleActivate = async (id: number) => {
    setError(null);
    setBusyId(id);
    try {
      await activateProfile(id);
      await onProfilesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "切换通道失败");
    } finally {
      setBusyId(null);
    }
  };

  const handleSaveDefaultPid = async (profile: EndpointProfile) => {
    setError(null);
    setBusyId(profile.id);
    try {
      const value = editingProfileId[profile.id] ?? profile.default_profile_id;
      await updateProfile(profile.id, { default_profile_id: value });
      await onProfilesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "保存默认 profileId 失败");
    } finally {
      setBusyId(null);
    }
  };

  const handleDelete = async (id: number) => {
    setError(null);
    setBusyId(id);
    try {
      await deleteProfile(id);
      await onProfilesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "删除通道失败");
    } finally {
      setBusyId(null);
    }
  };

  const handleCreate = async (event: React.FormEvent) => {
    event.preventDefault();
    setError(null);
    if (!newKey.trim() || !newName.trim() || !newJwUrl.trim()) {
      setError("请填写通道标识、名称与教务 Base URL");
      return;
    }
    setCreating(true);
    try {
      await createProfile({
        key: newKey.trim(),
        name: newName.trim(),
        jw_base_url: newJwUrl.trim(),
        ids_login_url: newIdsUrl.trim(),
        default_profile_id: newDefaultPid.trim(),
        use_vpn: newUseVpn,
      });
      setNewKey("");
      setNewName("");
      setNewJwUrl("https://");
      setNewDefaultPid("");
      await onProfilesChanged();
    } catch (err) {
      setError(err instanceof Error ? err.message : "新增通道失败");
    } finally {
      setCreating(false);
    }
  };

  return (
    <div className="space-y-5">
      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between gap-2">
          <div>
            <h2 className="text-base font-semibold">多通道配置（Endpoint Profile）</h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              禁止写死教务 URL：选课期间可一键切换公网入口、临时备用地址或本地 Mock 通道
            </p>
          </div>
        </div>

        {error && (
          <div className="mt-3 rounded-xl border border-rose-200 bg-rose-50 px-3 py-2 text-xs text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
            {error}
          </div>
        )}

        <div className="mt-4 space-y-3">
          {profiles.map((profile) => {
            const draftPid = editingProfileId[profile.id] ?? profile.default_profile_id;
            return (
              <div
                key={profile.id}
                className={`rounded-xl border p-4 transition ${
                  profile.is_active
                    ? "border-blue-300 bg-blue-50/40 dark:border-blue-800 dark:bg-blue-950/25"
                    : "border-slate-200 bg-slate-50/40 dark:border-slate-800 dark:bg-slate-950/40"
                }`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="min-w-0 flex-1 space-y-1">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="text-sm font-semibold">{profile.name}</span>
                      <span className="rounded bg-slate-200/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                        {profile.key}
                      </span>
                      {profile.use_vpn && (
                        <span className="rounded bg-indigo-100 px-1.5 py-0.5 text-[10px] font-medium text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                          走 VPN
                        </span>
                      )}
                      {profile.is_mock && (
                        <span className="rounded bg-amber-100 px-1.5 py-0.5 text-[10px] font-medium text-amber-800 dark:bg-amber-950 dark:text-amber-300">
                          Mock
                        </span>
                      )}
                    </div>
                    <p className="truncate font-mono text-xs text-slate-500 dark:text-slate-400">
                      JW: {profile.jw_base_url}
                    </p>
                    {profile.ids_login_url && (
                      <p className="truncate font-mono text-xs text-slate-500 dark:text-slate-400">
                        IDS: {profile.ids_login_url}
                      </p>
                    )}
                  </div>

                  <div className="flex items-center gap-2">
                    {profile.is_active ? (
                      <span className="inline-flex items-center gap-1 rounded-lg bg-blue-600 px-2.5 py-1.5 text-xs font-medium text-white">
                        <Check className="h-3.5 w-3.5" />
                        当前通道
                      </span>
                    ) : (
                      <button
                        type="button"
                        onClick={() => void handleActivate(profile.id)}
                        disabled={busyId === profile.id}
                        className="inline-flex items-center gap-1 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                      >
                        {busyId === profile.id && <Loader2 className="h-3 w-3 animate-spin" />}
                        设为当前
                      </button>
                    )}

                    {!profile.is_builtin && !profile.is_active && (
                      <button
                        type="button"
                        onClick={() => void handleDelete(profile.id)}
                        disabled={busyId === profile.id}
                        className="inline-flex h-8 w-8 items-center justify-center rounded-lg border border-rose-200 bg-rose-50 text-rose-600 hover:bg-rose-100 disabled:opacity-50 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-400 dark:hover:bg-rose-900/60"
                        title="删除自定义通道"
                      >
                        <Trash2 className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>

                <div className="mt-3 flex flex-wrap items-center gap-2 border-t border-slate-200/70 pt-2.5 dark:border-slate-800">
                  <span className="text-[11px] text-slate-500 dark:text-slate-400">
                    默认选课轮次 profileId：
                  </span>
                  <input
                    type="text"
                    value={draftPid}
                    onChange={(e) =>
                      setEditingProfileId((prev) => ({ ...prev, [profile.id]: e.target.value }))
                    }
                    placeholder="如 1776"
                    className="w-28 rounded-lg border border-slate-200 bg-white px-2 py-1 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
                  />
                  <button
                    type="button"
                    onClick={() => void handleSaveDefaultPid(profile)}
                    disabled={busyId === profile.id}
                    className="rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-[11px] font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    保存
                  </button>
                </div>
              </div>
            );
          })}
        </div>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <h3 className="text-sm font-semibold">新增临时备用通道</h3>
        <form onSubmit={handleCreate} className="mt-3 grid gap-3 sm:grid-cols-2">
          <input
            type="text"
            value={newKey}
            onChange={(e) => setNewKey(e.target.value)}
            placeholder="通道标识（英文，如 backup_2026）"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <input
            type="text"
            value={newName}
            onChange={(e) => setNewName(e.target.value)}
            placeholder="显示名称（如 选课备用域名）"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <input
            type="text"
            value={newJwUrl}
            onChange={(e) => setNewJwUrl(e.target.value)}
            placeholder="教务 Base URL（如 https://jw.shiep.edu.cn）"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <input
            type="text"
            value={newIdsUrl}
            onChange={(e) => setNewIdsUrl(e.target.value)}
            placeholder="IDS 登录地址（可选）"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <input
            type="text"
            value={newDefaultPid}
            onChange={(e) => setNewDefaultPid(e.target.value)}
            placeholder="默认 profileId（可选）"
            className="rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />
          <div className="flex items-center justify-between gap-2">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-600 dark:text-slate-400">
              <input
                type="checkbox"
                checked={newUseVpn}
                onChange={(e) => setNewUseVpn(e.target.checked)}
                className="rounded border-slate-300"
              />
              通过内置 VPN 访问
            </label>
            <button
              type="submit"
              disabled={creating}
              className="inline-flex items-center gap-1 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {creating ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : <Plus className="h-3.5 w-3.5" />}
              添加通道
            </button>
          </div>
        </form>
      </section>

      <section className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <BellRing className="h-4.5 w-4.5 text-blue-600 dark:text-blue-400" />
          <h3 className="text-sm font-semibold">外部通知 Webhook（飞书 / 钉钉 / Server酱）</h3>
        </div>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          抢课成功或检测到 Cookie 过期时自动推送消息，自动识别飞书、钉钉、Server酱与通用 JSON 格式。
        </p>

        <form onSubmit={handleSaveSettings} className="mt-3 space-y-3">
          <div className="flex flex-wrap items-center gap-3">
            <label className="inline-flex cursor-pointer items-center gap-1.5 text-xs text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={webhookEnabled}
                onChange={(e) => setWebhookEnabled(e.target.checked)}
                className="rounded border-slate-300"
              />
              启用 Webhook 推送
            </label>
          </div>

          <input
            type="text"
            value={webhookUrl}
            onChange={(e) => setWebhookUrl(e.target.value)}
            placeholder="https://open.feishu.cn/open-apis/bot/v2/hook/..."
            className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-2 font-mono text-xs text-slate-900 placeholder:text-slate-400 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:placeholder:text-slate-500 dark:focus:bg-slate-900"
          />

          <div className="grid gap-3 sm:grid-cols-2">
            <div>
              <label className="mb-1 block text-[11px] text-slate-500 dark:text-slate-400">
                默认轮询间隔 ms（≥1000）
              </label>
              <input
                type="number"
                min={1000}
                max={60000}
                value={defaultIntervalMs}
                onChange={(e) => setDefaultIntervalMs(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-900 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:focus:bg-slate-900"
              />
            </div>
            <div>
              <label className="mb-1 block text-[11px] text-slate-500 dark:text-slate-400">
                默认随机抖动 Jitter ms
              </label>
              <input
                type="number"
                min={0}
                max={5000}
                value={defaultJitterMs}
                onChange={(e) => setDefaultJitterMs(e.target.value)}
                className="w-full rounded-xl border border-slate-200 bg-slate-50 px-3 py-1.5 font-mono text-xs text-slate-900 outline-none focus:border-blue-500 focus:bg-white dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100 dark:focus:bg-slate-900"
              />
            </div>
          </div>

          {settingsMsg && (
            <div
              className={`rounded-xl border px-3 py-2 text-xs ${
                settingsMsg.ok
                  ? "border-emerald-200 bg-emerald-50 text-emerald-700 dark:border-emerald-900 dark:bg-emerald-950/50 dark:text-emerald-300"
                  : "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300"
              }`}
            >
              {settingsMsg.text}
            </div>
          )}

          <div className="flex flex-wrap items-center gap-2">
            <button
              type="submit"
              disabled={savingSettings}
              className="inline-flex items-center gap-1.5 rounded-xl bg-blue-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50"
            >
              {savingSettings && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
              保存配置
            </button>
            <button
              type="button"
              onClick={() => void handleTestWebhook()}
              disabled={testingWebhook || !webhookUrl.trim()}
              className="inline-flex items-center gap-1.5 rounded-xl border border-slate-200 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              {testingWebhook ? (
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
              ) : (
                <Send className="h-3.5 w-3.5" />
              )}
              发送测试通知
            </button>
          </div>
        </form>
      </section>

      <section className="rounded-2xl border border-emerald-200 bg-emerald-50/60 p-5 dark:border-emerald-900/70 dark:bg-emerald-950/30">
        <div className="flex items-center gap-2 text-emerald-900 dark:text-emerald-200">
          <ShieldCheck className="h-4.5 w-4.5" />
          <h3 className="text-sm font-semibold">FlClash 双向网络隔离策略（4 条硬规则）</h3>
        </div>
        <div className="mt-3 grid gap-3 sm:grid-cols-2">
          {ISOLATION_RULES.map((rule) => (
            <div
              key={rule.title}
              className="rounded-xl border border-emerald-200/70 bg-white/80 p-3 dark:border-emerald-900/50 dark:bg-slate-900/60"
            >
              <div className="text-xs font-semibold text-emerald-800 dark:text-emerald-300">
                {rule.title}
              </div>
              <p className="mt-1 text-[11px] leading-relaxed text-slate-600 dark:text-slate-400">
                {rule.desc}
              </p>
            </div>
          ))}
        </div>
        <div className="mt-3 space-y-2 rounded-xl border border-emerald-200/70 bg-white/80 p-3 text-[11px] text-slate-700 dark:border-emerald-900/50 dark:bg-slate-900/60 dark:text-slate-300">
          <div className="font-semibold text-emerald-800 dark:text-emerald-300">
            FlClash TUN 模式防 DNS 泄露共存配置（已实测通过）
          </div>
          <p className="leading-relaxed">
            若日常需要开启 FlClash TUN 模式，只需在覆写配置中将{" "}
            <code>+.shiep.edu.cn</code> 加入 <code>dns.fake-ip-filter</code>，并在规则顶部加入：
          </p>
          <pre className="overflow-x-auto rounded-lg bg-slate-950 p-2 font-mono text-[11px] text-emerald-300">
{`- PROCESS-NAME,SHIEP-Pipeline.exe,DIRECT
- DOMAIN-SUFFIX,shiep.edu.cn,DIRECT`}
          </pre>
        </div>
      </section>
    </div>
  );
}
