import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { api, ApiError } from "../lib/api";
import type { AppErrorInfo, Meta, Settings } from "../lib/types";

interface AppContextValue {
  devMode: boolean;
  setDevMode: (on: boolean) => void;
  meta: Meta | null;
  settings: Settings | null;
  reloadSettings: () => Promise<Settings | null>;
  error: AppErrorInfo | null;
  showError: (err: unknown) => void;
  clearError: () => void;
  settingsOpen: boolean;
  setSettingsOpen: (open: boolean) => void;
  devPanelOpen: boolean;
  setDevPanelOpen: (open: boolean) => void;
}

const Ctx = createContext<AppContextValue | null>(null);

export function toErrorInfo(err: unknown): AppErrorInfo {
  if (err instanceof ApiError) return err.info;
  if (err && typeof err === "object" && "code" in err && "message" in err) return err as AppErrorInfo;
  const e = err instanceof Error ? err : new Error(String(err));
  return {
    code: "UI_ERROR",
    title: { en: "Something went wrong", el: "Κάτι πήγε στραβά" },
    message: e.message || { en: "An unexpected problem happened in the app.", el: "Παρουσιάστηκε ένα απρόσμενο πρόβλημα στην εφαρμογή." },
    hint: {
      en: "Try again. If it happens again, copy the error and send it to support.",
      el: "Δοκιμάστε ξανά. Αν ξανασυμβεί, αντιγράψτε το σφάλμα και στείλτε το στην υποστήριξη.",
    },
    details: e.stack || String(err),
    time: new Date().toISOString(),
  };
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [devMode, setDevModeState] = useState<boolean>(() => {
    try {
      return localStorage.getItem("autolisting.devMode") === "1";
    } catch {
      return false;
    }
  });
  const [meta, setMeta] = useState<Meta | null>(null);
  const [settings, setSettings] = useState<Settings | null>(null);
  const [error, setError] = useState<AppErrorInfo | null>(null);
  const [settingsOpen, setSettingsOpen] = useState(false);
  const [devPanelOpen, setDevPanelOpen] = useState(false);

  const setDevMode = useCallback((on: boolean) => {
    setDevModeState(on);
    try {
      localStorage.setItem("autolisting.devMode", on ? "1" : "0");
    } catch {
      /* ignore */
    }
    if (!on) setDevPanelOpen(false);
  }, []);

  const showError = useCallback((err: unknown) => setError(toErrorInfo(err)), []);
  const clearError = useCallback(() => setError(null), []);

  const reloadSettings = useCallback(async () => {
    try {
      const s = await api.settings();
      setSettings(s);
      return s;
    } catch (err) {
      showError(err);
      return null;
    }
  }, [showError]);

  useEffect(() => {
    api.meta().then(setMeta).catch(showError);
    reloadSettings();
  }, [reloadSettings, showError]);

  // Ctrl/Cmd + Shift + D toggles developer mode.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.ctrlKey || e.metaKey) && e.shiftKey && e.key.toLowerCase() === "d") {
        e.preventDefault();
        setDevMode(!devMode);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [devMode, setDevMode]);

  const value = useMemo(
    () => ({
      devMode,
      setDevMode,
      meta,
      settings,
      reloadSettings,
      error,
      showError,
      clearError,
      settingsOpen,
      setSettingsOpen,
      devPanelOpen,
      setDevPanelOpen,
    }),
    [devMode, setDevMode, meta, settings, reloadSettings, error, showError, clearError, settingsOpen, devPanelOpen],
  );
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>;
}

export function useApp(): AppContextValue {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useApp must be used inside <AppProvider>");
  return ctx;
}
