import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from "react";
import { I18nProvider } from "react-aria-components";
import { EL } from "./el";

export type Lang = "en" | "el";

/** Text the backend sends in both languages, or a plain string. */
export type Text = string | { en: string; el: string };

type Params = Record<string, string | number | null | undefined>;

const STORAGE_KEY = "autolisting.lang";

function fill(template: string, params?: Params): string {
  if (!params) return template;
  return template.replace(/\{(\w+)\}/g, (_, key: string) => String(params[key] ?? ""));
}

/** Translate an English UI string (the dictionary key) into the chosen language. */
export function translate(lang: Lang, key: string, params?: Params): string {
  return fill(lang === "el" ? (EL[key] ?? key) : key, params);
}

/** Pick the chosen language from backend text. */
export function textIn(lang: Lang, text: Text | null | undefined): string {
  if (text == null) return "";
  if (typeof text === "string") return lang === "el" ? (EL[text] ?? text) : text;
  return text[lang] || text.en || "";
}

function initialLang(): Lang {
  try {
    const saved = localStorage.getItem(STORAGE_KEY);
    if (saved === "en" || saved === "el") return saved;
  } catch {
    /* ignore */
  }
  return navigator.language?.toLowerCase().startsWith("el") ? "el" : "en";
}

interface I18nValue {
  lang: Lang;
  setLang: (lang: Lang) => void;
  /** t("Find private listings"), t("{n} photos", { n: 3 }) */
  t: (key: string, params?: Params) => string;
  /** Backend text in the chosen language. */
  tx: (text: Text | null | undefined) => string;
  /** "1 listing" / "3 listings": both forms are dictionary keys containing {n}. */
  tn: (n: number, one: string, many: string, params?: Params) => string;
}

const Ctx = createContext<I18nValue | null>(null);

export function LangProvider({ children }: { children: ReactNode }) {
  const [lang, setLangState] = useState<Lang>(initialLang);

  const setLang = useCallback((next: Lang) => {
    setLangState(next);
    try {
      localStorage.setItem(STORAGE_KEY, next);
    } catch {
      /* ignore */
    }
  }, []);

  useEffect(() => {
    document.documentElement.lang = lang;
  }, [lang]);

  const value = useMemo<I18nValue>(
    () => ({
      lang,
      setLang,
      t: (key, params) => translate(lang, key, params),
      tx: (text) => textIn(lang, text),
      tn: (n, one, many, params) => translate(lang, n === 1 ? one : many, { n, ...params }),
    }),
    [lang, setLang],
  );

  return (
    <Ctx.Provider value={value}>
      <I18nProvider locale={lang === "el" ? "el-GR" : "en-GB"}>{children}</I18nProvider>
    </Ctx.Provider>
  );
}

export function useT(): I18nValue {
  const ctx = useContext(Ctx);
  if (!ctx) throw new Error("useT must be used inside <LangProvider>");
  return ctx;
}
