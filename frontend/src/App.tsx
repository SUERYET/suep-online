import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import FirstRunNoticeModal from "@/components/FirstRunNoticeModal";
import AppShell, { type NavTab } from "@/layouts/AppShell";
import AcademicPage from "@/pages/AcademicPage";
import CampusBrowserPage from "@/pages/CampusBrowserPage";
import CourseSelectorPage from "@/pages/CourseSelectorPage";
import DashboardPage from "@/pages/DashboardPage";
import SettingsPage from "@/pages/SettingsPage";
import {
  createEventStream,
  fetchAuthStatus,
  fetchCredentialMetadata,
  fetchHealth,
  fetchProfiles,
  fetchVpnStatus,
  loginWithPlaywright,
  probeNetwork,
  startVpn,
  type AuthStatus,
  type CredentialMetadata,
  type EndpointProfile,
  type EventRecord,
  type NetworkProbeResult,
  type VpnStatus,
} from "@/services/api";
import { playSuccessChime, sendCourseSuccessNotification } from "@/utils/notify";

export default function App() {
  const [activeTab, setActiveTab] = useState<NavTab>("dashboard");
  const [showFirstRunNotice, setShowFirstRunNotice] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("suep-first-run-notice-v1") !== "accepted";
    } catch {
      return true;
    }
  });
  const [darkMode, setDarkMode] = useState<boolean>(() => {
    if (typeof window === "undefined") return false;
    return document.documentElement.classList.contains("dark");
  });

  const [backendOnline, setBackendOnline] = useState(false);
  const [vpnStatus, setVpnStatus] = useState<VpnStatus | null>(null);
  const [authStatus, setAuthStatus] = useState<AuthStatus | null>(null);
  const [profiles, setProfiles] = useState<EndpointProfile[]>([]);
  const [probeResult, setProbeResult] = useState<NetworkProbeResult | null>(null);
  const [probing, setProbing] = useState(false);

  // Kept strictly in React memory (never localStorage) for smooth reuse between VPN & Auth panels.
  const [sharedUsername, setSharedUsername] = useState("");
  const [sharedPassword, setSharedPassword] = useState("");

  const [credentialMeta, setCredentialMeta] = useState<CredentialMetadata | null>(null);
  const [rememberCredentials, setRememberCredentials] = useState(true);
  const [autoConnectOnLaunch, setAutoConnectOnLaunch] = useState<boolean>(() => {
    try {
      return window.localStorage.getItem("suep-auto-connect-v1") === "true";
    } catch {
      return false;
    }
  });
  const [quickConnecting, setQuickConnecting] = useState(false);
  const [quickConnectStatus, setQuickConnectStatus] = useState<{
    kind: "info" | "ok" | "err";
    text: string;
  } | null>(null);
  const autoConnectRanRef = useRef(false);
  const quickConnectingRef = useRef(false);

  const [notifyEnabled, setNotifyEnabled] = useState(false);
  const [soundEnabled, setSoundEnabled] = useState(true);
  const notifyRef = useRef(notifyEnabled);
  const soundRef = useRef(soundEnabled);
  notifyRef.current = notifyEnabled;
  soundRef.current = soundEnabled;

  const [events, setEvents] = useState<EventRecord[]>([]);
  const [sseConnected, setSseConnected] = useState(false);
  const initialReplayDoneRef = useRef(false);

  const activeProfile = useMemo(
    () => profiles.find((p) => p.is_active) ?? null,
    [profiles],
  );

  useEffect(() => {
    document.documentElement.classList.toggle("dark", darkMode);
    try {
      window.localStorage.setItem("suep-theme", darkMode ? "dark" : "light");
    } catch {
      // Ignore storage errors
    }
  }, [darkMode]);

  useEffect(() => {
    try {
      window.localStorage.setItem("suep-auto-connect-v1", autoConnectOnLaunch ? "true" : "false");
    } catch {
      // Ignore storage errors
    }
  }, [autoConnectOnLaunch]);

  const refreshProfiles = useCallback(async () => {
    const list = await fetchProfiles();
    setProfiles(list);
  }, []);

  const refreshAll = useCallback(async () => {
    try {
      await fetchHealth();
      setBackendOnline(true);
      const [vpn, auth, profileList, cred] = await Promise.all([
        fetchVpnStatus(),
        fetchAuthStatus(),
        fetchProfiles(),
        fetchCredentialMetadata(),
      ]);
      setVpnStatus(vpn);
      setAuthStatus(auth);
      setProfiles(profileList);
      setCredentialMeta(cred);
      if (cred.saved) {
        setRememberCredentials(true);
        if (cred.username) {
          setSharedUsername((prev) => (prev === "" ? cred.username ?? "" : prev));
        }
      }
    } catch {
      setBackendOnline(false);
    }
  }, []);

  const handleQuickConnectAll = useCallback(async () => {
    if (quickConnectingRef.current || !activeProfile || activeProfile.is_mock) return;
    const hasInline = Boolean(sharedUsername.trim() && sharedPassword);
    if (!hasInline && !credentialMeta?.saved) {
      setQuickConnectStatus({
        kind: "err",
        text: "请先输入学号密码，或保存本机加密凭据",
      });
      return;
    }

    quickConnectingRef.current = true;
    setQuickConnecting(true);
    try {
      const userPayload = sharedUsername.trim() || undefined;
      const passPayload = sharedPassword || undefined;

      if (activeProfile.use_vpn && vpnStatus?.state !== "connected") {
        setQuickConnectStatus({ kind: "info", text: "正在连接校园网 VPN..." });
        const nextVpn = await startVpn({
          username: userPayload,
          password: passPayload,
          remember: rememberCredentials,
        });
        setVpnStatus(nextVpn);
        if (nextVpn.state !== "connected") {
          setQuickConnectStatus({
            kind: "err",
            text: nextVpn.last_error ?? "VPN 连接未成功，请检查账号密码或网络环境",
          });
          return;
        }
        const nextMeta = await fetchCredentialMetadata().catch(() => null);
        if (nextMeta) setCredentialMeta(nextMeta);
      }

      const probe = await probeNetwork().catch(() => null);
      if (probe) setProbeResult(probe);

      if (!authStatus?.valid) {
        setQuickConnectStatus({
          kind: "info",
          text: activeProfile.use_vpn
            ? "VPN 已就绪，正在自动登录教务系统..."
            : "正在自动登录教务系统...",
        });
        const loginRes = await loginWithPlaywright({
          username: userPayload,
          password: passPayload,
          headless: true,
          remember: rememberCredentials,
        });
        if (loginRes.status) {
          setAuthStatus(loginRes.status);
        }
        if (!loginRes.ok) {
          setQuickConnectStatus({
            kind: "err",
            text: loginRes.message || "教务自动登录未成功",
          });
          return;
        }
      }

      if (window.suepDesktop?.isElectron) {
        void window.suepDesktop.syncCampusSession();
      }
      const latestMeta = await fetchCredentialMetadata().catch(() => null);
      if (latestMeta) setCredentialMeta(latestMeta);
      setQuickConnectStatus({ kind: "ok", text: "VPN 与教务会话已全部就绪" });
    } catch (err) {
      setQuickConnectStatus({
        kind: "err",
        text: err instanceof Error ? err.message : "一键连接失败",
      });
    } finally {
      quickConnectingRef.current = false;
      setQuickConnecting(false);
    }
  }, [
    activeProfile,
    authStatus?.valid,
    credentialMeta?.saved,
    rememberCredentials,
    sharedPassword,
    sharedUsername,
    vpnStatus?.state,
  ]);

  useEffect(() => {
    if (
      !backendOnline ||
      !autoConnectOnLaunch ||
      !credentialMeta?.saved ||
      !activeProfile ||
      activeProfile.is_mock ||
      autoConnectRanRef.current
    ) {
      return;
    }
    autoConnectRanRef.current = true;
    if ((!activeProfile.use_vpn || vpnStatus?.state === "connected") && authStatus?.valid) {
      return;
    }
    void handleQuickConnectAll();
  }, [
    activeProfile,
    authStatus?.valid,
    autoConnectOnLaunch,
    backendOnline,
    credentialMeta?.saved,
    handleQuickConnectAll,
    vpnStatus?.state,
  ]);

  const handleProbe = useCallback(async () => {
    setProbing(true);
    try {
      const result = await probeNetwork();
      setProbeResult(result);
    } catch {
      setProbeResult(null);
    } finally {
      setProbing(false);
    }
  }, []);

  useEffect(() => {
    void refreshAll();
  }, [refreshAll]);

  useEffect(() => {
    if (window.suepDesktop?.isElectron) {
      void window.suepDesktop.setCampusProxy(vpnStatus?.socks_url ?? null);
    }
  }, [vpnStatus?.socks_url]);

  useEffect(() => {
    const source = createEventStream(60);

    source.onopen = () => {
      setSseConnected(true);
      window.setTimeout(() => {
        initialReplayDoneRef.current = true;
      }, 500);
    };

    source.onerror = () => {
      setSseConnected(false);
    };

    source.addEventListener("log", (ev) => {
      try {
        const record = JSON.parse((ev as MessageEvent<string>).data) as EventRecord;
        setEvents((prev) => {
          if (prev.some((item) => item.id === record.id)) {
            return prev;
          }
          const next = [...prev, record];
          return next.length > 200 ? next.slice(next.length - 200) : next;
        });

        if (record.channel === "vpn") {
          void fetchVpnStatus().then(setVpnStatus).catch(() => {});
        } else if (record.channel === "auth") {
          void fetchAuthStatus().then(setAuthStatus).catch(() => {});
        } else if (
          initialReplayDoneRef.current &&
          record.channel === "selector" &&
          record.data?.action === "course_selected"
        ) {
          if (soundRef.current) {
            playSuccessChime();
          }
          if (notifyRef.current) {
            sendCourseSuccessNotification(String(record.data.course_name ?? record.data.course_id ?? ""));
          }
        }
      } catch {
        // Ignore malformed SSE payloads
      }
    });

    return () => {
      source.close();
    };
  }, []);

  return (
    <>
    <AppShell
      activeTab={activeTab}
      onTabChange={setActiveTab}
      darkMode={darkMode}
      onToggleDarkMode={() => setDarkMode((prev) => !prev)}
      backendOnline={backendOnline}
      vpnStatus={vpnStatus}
      authStatus={authStatus}
      probeResult={probeResult}
      probing={probing}
      onProbe={() => void handleProbe()}
      onRefreshAll={() => void refreshAll()}
    >
      {activeTab === "dashboard" && (
        <DashboardPage
          vpnStatus={vpnStatus}
          authStatus={authStatus}
          activeProfile={activeProfile}
          probeResult={probeResult}
          probing={probing}
          sharedUsername={sharedUsername}
          sharedPassword={sharedPassword}
          credentialMeta={credentialMeta}
          rememberCredentials={rememberCredentials}
          autoConnectOnLaunch={autoConnectOnLaunch}
          quickConnecting={quickConnecting}
          quickConnectStatus={quickConnectStatus}
          events={events}
          sseConnected={sseConnected}
          onUsernameChange={setSharedUsername}
          onPasswordChange={setSharedPassword}
          onRememberCredentialsChange={setRememberCredentials}
          onCredentialMetaChange={(meta) => {
            setCredentialMeta(meta);
            if (!meta.saved) {
              setAutoConnectOnLaunch(false);
            }
          }}
          onAutoConnectOnLaunchChange={setAutoConnectOnLaunch}
          onQuickConnectAll={() => void handleQuickConnectAll()}
          onVpnStatusChange={setVpnStatus}
          onAuthStatusChange={setAuthStatus}
          onProbe={() => void handleProbe()}
          onClearEvents={() => setEvents([])}
        />
      )}

      {activeTab === "selector" && (
        <CourseSelectorPage
          profiles={profiles}
          activeProfile={activeProfile}
          authStatus={authStatus}
          events={events}
          sseConnected={sseConnected}
          notifyEnabled={notifyEnabled}
          soundEnabled={soundEnabled}
          onNotifyEnabledChange={setNotifyEnabled}
          onSoundEnabledChange={setSoundEnabled}
          onAuthStatusChange={setAuthStatus}
          onProfilesChanged={async () => {
            await refreshProfiles();
            await handleProbe();
          }}
          onGoToDashboard={() => setActiveTab("dashboard")}
          onClearEvents={() => setEvents([])}
        />
      )}

      {activeTab === "academic" && (
        <AcademicPage
          profiles={profiles}
          activeProfile={activeProfile}
          authStatus={authStatus}
          onAuthStatusChange={setAuthStatus}
          onProfilesChanged={async () => {
            await refreshProfiles();
            await handleProbe();
          }}
          onGoToDashboard={() => setActiveTab("dashboard")}
        />
      )}

      {activeTab === "browser" && (
        <CampusBrowserPage vpnStatus={vpnStatus} authStatus={authStatus} />
      )}

      {activeTab === "settings" && (
        <SettingsPage
          profiles={profiles}
          onProfilesChanged={async () => {
            await refreshProfiles();
            await handleProbe();
          }}
        />
      )}
    </AppShell>
    <FirstRunNoticeModal
      open={showFirstRunNotice}
      onAccept={() => {
        try {
          window.localStorage.setItem("suep-first-run-notice-v1", "accepted");
        } catch {
          // Ignore storage errors
        }
        setShowFirstRunNotice(false);
      }}
    />
    </>
  );
}
