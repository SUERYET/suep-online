const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("suepDesktop", {
  isElectron: true,
  platform: process.platform,
  setCampusProxy: (socksUrl) => ipcRenderer.invoke("campus:set-proxy", socksUrl),
  getCampusProxy: () => ipcRenderer.invoke("campus:get-proxy"),
  syncCampusCookies: (cookies, jwBaseUrl) =>
    ipcRenderer.invoke("campus:sync-cookies", { cookies, jwBaseUrl }),
  syncCampusSession: () => ipcRenderer.invoke("campus:sync-session"),
  openCampusWindow: (url) => ipcRenderer.invoke("campus:open-window", url),
});
