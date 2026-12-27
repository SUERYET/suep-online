// SPDX-License-Identifier: GPL-3.0-only
// SUEP Online Desktop - https://github.com/sueryet/suep-online
// Free open-source software. Keep the single-instance lock, GPL-3.0 license,
// and free/anti-resale notices intact when modifying or redistributing.

const { app, BrowserWindow, ipcMain, session, shell } = require("electron");
const { spawn } = require("node:child_process");
const fs = require("node:fs");
const http = require("node:http");
const path = require("node:path");

const BACKEND_HOST = "127.0.0.1";
const BACKEND_PORT = Number(process.env.SUEP_PORT || 18000);
const BACKEND_URL = `http://${BACKEND_HOST}:${BACKEND_PORT}`;
const CAMPUS_PARTITION = "persist:campus";

const REPO_ROOT = path.resolve(__dirname, "..");
const BACKEND_DIR = path.join(REPO_ROOT, "backend");
const APP_ICON_PATH = path.join(__dirname, "assets", "icon.ico");
const APP_ICON = fs.existsSync(APP_ICON_PATH) ? APP_ICON_PATH : undefined;

let mainWindow = null;
let backendProc = null;
let ownsBackend = false;
let currentCampusProxy = null;

function isCampusHost(urlString) {
  try {
    const parsed = new URL(urlString);
    return parsed.hostname === "shiep.edu.cn" || parsed.hostname.endsWith(".shiep.edu.cn");
  } catch {
    return false;
  }
}

function normalizeProxyForElectron(socksUrl) {
  if (!socksUrl || typeof socksUrl !== "string") return null;
  const trimmed = socksUrl.trim();
  if (!trimmed) return null;
  if (trimmed.startsWith("socks5h://")) {
    return "socks5://" + trimmed.slice("socks5h://".length);
  }
  return trimmed;
}

function httpGetJson(url, timeoutMs = 1500, headers = {}) {
  return new Promise((resolve, reject) => {
    const req = http.get(url, { timeout: timeoutMs, headers }, (res) => {
      let body = "";
      res.on("data", (chunk) => {
        body += chunk;
      });
      res.on("end", () => {
        if (res.statusCode && res.statusCode >= 200 && res.statusCode < 300) {
          resolve(body);
        } else {
          reject(new Error(`HTTP ${res.statusCode}`));
        }
      });
    });
    req.on("timeout", () => {
      req.destroy(new Error("timeout"));
    });
    req.on("error", reject);
  });
}

function httpPostBestEffort(url, timeoutMs = 1200) {
  return new Promise((resolve) => {
    const req = http.request(url, { method: "POST", timeout: timeoutMs }, () => resolve());
    req.on("timeout", () => {
      req.destroy();
      resolve();
    });
    req.on("error", () => resolve());
    req.end();
  });
}

async function waitForBackend(timeoutMs = 20000) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    try {
      await httpGetJson(`${BACKEND_URL}/api/health`, 1200);
      return true;
    } catch {
      await new Promise((r) => setTimeout(r, 350));
    }
  }
  return false;
}

async function ensureBackendRunning() {
  try {
    await httpGetJson(`${BACKEND_URL}/api/health`, 1000);
    ownsBackend = false;
    return;
  } catch {
    // Not running yet — spawn backend ourselves.
  }

  const venvPython = path.join(BACKEND_DIR, ".venv", "Scripts", "python.exe");
  const cmd = fs.existsSync(venvPython) ? venvPython : "uv";
  const args = fs.existsSync(venvPython)
    ? ["-m", "uvicorn", "app.main:app", "--host", BACKEND_HOST, "--port", String(BACKEND_PORT)]
    : ["run", "uvicorn", "app.main:app", "--host", BACKEND_HOST, "--port", String(BACKEND_PORT)];

  backendProc = spawn(cmd, args, {
    cwd: BACKEND_DIR,
    env: { ...process.env, SUEP_PORT: String(BACKEND_PORT) },
    windowsHide: true,
    stdio: "ignore",
  });
  ownsBackend = true;

  backendProc.on("exit", () => {
    backendProc = null;
  });

  const ready = await waitForBackend(20000);
  if (!ready) {
    throw new Error(`本地后端未在 20 秒内启动（${BACKEND_URL}）`);
  }
}

async function writeCampusCookies(campusSession, cookies, jwBaseUrl) {
  const targetUrl = jwBaseUrl || "http://jw.shiep.edu.cn";
  let urls = [targetUrl];
  try {
    const parsed = new URL(targetUrl);
    if (parsed.hostname.toLowerCase() === "jw.shiep.edu.cn") {
      urls = ["http://jw.shiep.edu.cn", "https://jw.shiep.edu.cn"];
    }
  } catch {
    urls = ["http://jw.shiep.edu.cn", "https://jw.shiep.edu.cn"];
  }

  let written = 0;
  for (const [name, value] of Object.entries(cookies || {})) {
    if (!name || typeof value !== "string") continue;
    for (const url of urls) {
      await campusSession.cookies.set({
        url,
        name,
        value,
        path: "/",
      });
    }
    written += 1;
  }
  return written;
}

async function configureCampusSession() {
  const campusSession = session.fromPartition(CAMPUS_PARTITION);
  // Isolate campus browser from system / FlClash proxy by default.
  await campusSession.setProxy({ mode: "direct" });
  currentCampusProxy = null;

  // Rewrite CAS service=https://jw.shiep.edu.cn... -> http://jw.shiep.edu.cn...
  // because SHIEP IDS only registers the HTTP service URL and rejects HTTPS with "应用未注册".
  campusSession.webRequest.onBeforeRequest(
    { urls: ["https://ids.shiep.edu.cn/authserver/login*"] },
    (details, callback) => {
      try {
        const parsed = new URL(details.url);
        const service = parsed.searchParams.get("service");
        if (service && service.startsWith("https://jw.shiep.edu.cn")) {
          parsed.searchParams.set("service", "http://" + service.slice("https://".length));
          callback({ redirectURL: parsed.toString() });
          return;
        }
      } catch {
        // Ignore malformed URLs
      }
      callback({});
    },
  );

  // Accept legacy/self-signed certs only for *.shiep.edu.cn inside this isolated partition.
  campusSession.setCertificateVerifyProc((request, callback) => {
    const host = (request.hostname || "").toLowerCase();
    if (host === "shiep.edu.cn" || host.endsWith(".shiep.edu.cn")) {
      callback(0);
      return;
    }
    callback(-3); // default verification
  });
  return campusSession;
}

function createCampusPopupWindow(targetUrl) {
  const popup = new BrowserWindow({
    width: 1180,
    height: 780,
    minWidth: 800,
    minHeight: 560,
    backgroundColor: "#ffffff",
    autoHideMenuBar: true,
    icon: APP_ICON,
    title: "SUEP Online · 校园网独立窗口",
    webPreferences: {
      partition: CAMPUS_PARTITION,
      contextIsolation: true,
      nodeIntegration: false,
    },
  });
  popup.loadURL(targetUrl).catch(() => {});
  return popup;
}

function registerIpcHandlers(campusSession) {
  ipcMain.handle("campus:set-proxy", async (_event, socksUrl) => {
    const normalized = normalizeProxyForElectron(socksUrl);
    if (normalized) {
      await campusSession.setProxy({
        proxyRules: normalized,
        proxyBypassRules: "127.0.0.1,localhost",
      });
      currentCampusProxy = normalized;
    } else {
      await campusSession.setProxy({ mode: "direct" });
      currentCampusProxy = null;
    }
    return { ok: true, proxy: currentCampusProxy };
  });

  ipcMain.handle("campus:get-proxy", async () => {
    return currentCampusProxy;
  });

  ipcMain.handle("campus:sync-cookies", async (_event, payload) => {
    const cookies = payload?.cookies || {};
    const jwBaseUrl = payload?.jwBaseUrl || "http://jw.shiep.edu.cn";
    const written = await writeCampusCookies(campusSession, cookies, jwBaseUrl);
    return { ok: true, written };
  });

  ipcMain.handle("campus:sync-session", async () => {
    try {
      const raw = await httpGetJson(`${BACKEND_URL}/api/auth/desktop-cookies`, 3000, {
        "X-SUEP-Desktop": "1",
      });
      const data = JSON.parse(raw);
      const written = await writeCampusCookies(
        campusSession,
        data.cookies || {},
        data.jw_base_url || "http://jw.shiep.edu.cn",
      );
      return { ok: true, written, authenticated: Boolean(data.authenticated) };
    } catch (err) {
      return { ok: false, written: 0, error: String(err) };
    }
  });

  ipcMain.handle("campus:open-window", async (_event, url) => {
    if (typeof url !== "string" || (!url.startsWith("http://") && !url.startsWith("https://"))) {
      return { ok: false, error: "仅支持 http:// 或 https:// 地址" };
    }
    createCampusPopupWindow(url);
    return { ok: true };
  });
}

function createMainWindow() {
  mainWindow = new BrowserWindow({
    width: 1360,
    height: 880,
    minWidth: 960,
    minHeight: 640,
    backgroundColor: "#020617",
    autoHideMenuBar: true,
    icon: APP_ICON,
    title: "SUEP Online",
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true,
      nodeIntegration: false,
      webviewTag: true,
    },
  });

  mainWindow.webContents.setWindowOpenHandler(({ url }) => {
    if (isCampusHost(url)) {
      createCampusPopupWindow(url);
      return { action: "deny" };
    }
    shell.openExternal(url).catch(() => {});
    return { action: "deny" };
  });

  mainWindow.loadURL(BACKEND_URL);

  mainWindow.on("closed", () => {
    mainWindow = null;
  });
}

let isQuitting = false;

app.on("before-quit", async (event) => {
  if (isQuitting || !ownsBackend || !backendProc) return;
  event.preventDefault();
  isQuitting = true;

  await httpPostBestEffort(`${BACKEND_URL}/api/vpn/stop`, 1500);
  const pid = backendProc.pid;
  if (pid) {
    if (process.platform === "win32") {
      spawn("taskkill", ["/PID", String(pid), "/T", "/F"], { windowsHide: true });
    } else {
      try {
        backendProc.kill("SIGTERM");
      } catch {
        // Ignore already exited
      }
    }
  }
  backendProc = null;
  app.quit();
});

if (process.platform === "win32") {
  app.setAppUserModelId("com.suep.online");
}

const gotSingleInstanceLock = app.requestSingleInstanceLock();
if (!gotSingleInstanceLock) {
  app.quit();
} else {
  app.on("second-instance", () => {
    if (mainWindow) {
      if (mainWindow.isMinimized()) {
        mainWindow.restore();
      }
      mainWindow.show();
      mainWindow.focus();
    }
  });

  app.whenReady().then(async () => {
    try {
      const campusSession = await configureCampusSession();
      registerIpcHandlers(campusSession);
      await ensureBackendRunning();
      createMainWindow();
    } catch (err) {
      console.error("Failed to start SUEP Online desktop:", err);
      app.quit();
    }

    app.on("activate", () => {
      if (BrowserWindow.getAllWindows().length === 0) {
        createMainWindow();
      }
    });
  });
}

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") {
    app.quit();
  }
});
