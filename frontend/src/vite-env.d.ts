/// <reference types="vite/client" />

interface SuepDesktopBridge {
  isElectron: boolean;
  platform: string;
  setCampusProxy: (socksUrl: string | null) => Promise<{ ok: boolean; proxy: string | null }>;
  getCampusProxy: () => Promise<string | null>;
  syncCampusCookies: (
    cookies: Record<string, string>,
    jwBaseUrl: string,
  ) => Promise<{ ok: boolean; written: number }>;
  syncCampusSession: () => Promise<{
    ok: boolean;
    written: number;
    authenticated?: boolean;
    error?: string;
  }>;
  openCampusWindow: (url: string) => Promise<{ ok: boolean; error?: string }>;
}

declare global {
  interface Window {
    suepDesktop?: SuepDesktopBridge;
  }
}

export {};
