import { Button, Dialog, Modal, Switch } from "krts.ui";
import { useEffect, useState, type ReactNode } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { Settings } from "../lib/types";
import { useApp } from "./AppContext";
import { NameModelSettings } from "./NameModelSettings";
import { Callout, InfoTip, NumberInput, SectionTitle, TextInput } from "./ui";

type TestResult = Awaited<ReturnType<typeof api.testSettings>>;

function SwitchRow({ label, info, isSelected, onChange }: { label: string; info?: ReactNode; isSelected: boolean; onChange: (v: boolean) => void }) {
  return (
    <div className="flex items-center justify-between gap-4">
      <div className="flex items-center gap-1">
        <span className="text-sm">{label}</span>
        {info ? <InfoTip>{info}</InfoTip> : null}
      </div>
      <Switch size="sm" aria-label={label} isSelected={isSelected} onChange={onChange} />
    </div>
  );
}

export function SettingsDialog() {
  const { settingsOpen, setSettingsOpen, settings, reloadSettings, showError, devMode, setDevMode } = useApp();
  const { t, tx, lang, setLang } = useT();
  const [draft, setDraft] = useState<Partial<Settings>>({});
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [result, setResult] = useState<TestResult | null>(null);

  useEffect(() => {
    if (settingsOpen && settings) {
      setDraft({ ...settings, crm_password: "" });
      setResult(null);
    }
  }, [settingsOpen, settings]);

  const set = (patch: Partial<Settings>) => setDraft((d) => ({ ...d, ...patch }));

  const save = async (andTest = false) => {
    setSaving(true);
    try {
      await api.saveSettings(draft);
      await reloadSettings();
      if (andTest) {
        setTesting(true);
        setResult(await api.testSettings());
      } else {
        setSettingsOpen(false);
      }
    } catch (err) {
      showError(err);
    } finally {
      setSaving(false);
      setTesting(false);
    }
  };

  return (
    <Modal isOpen={settingsOpen} onOpenChange={setSettingsOpen} size="lg" className="max-w-xl">
      <Dialog
        title={t("Settings")}
        className="max-h-[88vh]"
        footer={() => (
          <>
            <Button size="sm" variant="secondary" onPress={() => save(true)} isPending={testing} isDisabled={saving && !testing}>
              {t("Save & test")}
            </Button>
            <Button size="sm" variant="primary" onPress={() => save(false)} isPending={saving && !testing}>
              {t("Save")}
            </Button>
          </>
        )}
      >
        <div className="-mx-6 flex min-h-0 flex-col gap-6 overflow-y-auto px-6">
          <section className="flex flex-col gap-3">
            <SectionTitle>React Real Estate CRM</SectionTitle>
            <TextInput
              label={t("CRM address")}
              value={draft.crm_base_url || ""}
              onChange={(v) => set({ crm_base_url: v })}
              placeholder="https://www.reactestate.gr"
            />
            <div className="grid gap-3 sm:grid-cols-2">
              <TextInput
                label={t("Username")}
                value={draft.crm_username || ""}
                onChange={(v) => set({ crm_username: v })}
                autoComplete="username"
              />
              <TextInput
                label={t("Password")}
                info={t("Stored only on this computer.")}
                type="password"
                value={draft.crm_password || ""}
                onChange={(v) => set({ crm_password: v })}
                autoComplete="current-password"
                placeholder={settings?.crm_password_set ? t("•••••••• (saved)") : ""}
              />
            </div>
            {result ? (
              <div className="flex flex-col gap-2">
                <Callout
                  tone={result.crm.ok ? "success" : "danger"}
                  title={result.crm.ok ? t("Connected to the CRM as {user}", { user: result.crm.user }) : t("Could not sign in to the CRM")}
                >
                  {!result.crm.ok ? tx(result.crm.error?.hint) || tx(result.crm.error?.message) : null}
                </Callout>
                <Callout
                  tone={result.chrome.ok ? "success" : "danger"}
                  title={
                    result.chrome.ok
                      ? t("Google Chrome {version} found", { version: result.chrome.version ?? "" })
                      : t("Google Chrome was not found")
                  }
                >
                  {!result.chrome.ok ? tx(result.chrome.error?.hint) : null}
                </Callout>
              </div>
            ) : null}
          </section>

          <section className="flex flex-col gap-3 border-t border-line-subtle pt-5">{settingsOpen ? <NameModelSettings /> : null}</section>

          <section className="flex flex-col gap-3 border-t border-line-subtle pt-5">
            <SectionTitle>{t("App")}</SectionTitle>
            <SwitchRow
              label={t("Greek interface")}
              info={t("Show the app in Greek. You can also switch with the ΕΛ/EN button at the top.")}
              isSelected={lang === "el"}
              onChange={(on) => setLang(on ? "el" : "en")}
            />
            <SwitchRow
              label={t("Developer mode")}
              info={t("Shows logs, raw data and tools behind the scenes (Ctrl+Shift+D).")}
              isSelected={devMode}
              onChange={setDevMode}
            />
          </section>

          {devMode ? (
            <section className="flex flex-col gap-3 rounded-[12px] border border-line-subtle bg-surface/60 p-4">
              <SectionTitle>{t("Advanced")}</SectionTitle>
              <SwitchRow
                label={t("Dry run")}
                info={t("Prepare everything but never send anything to the CRM.")}
                isSelected={!!draft.dry_run}
                onChange={(v) => set({ dry_run: v })}
              />
              <SwitchRow
                label={t("Show the search browser")}
                info={t("Let the Chrome window that reads the sites be visible.")}
                isSelected={!!draft.show_browser}
                onChange={(v) => set({ show_browser: v })}
              />
              <div className="grid gap-3 sm:grid-cols-2">
                <NumberInput
                  label={t("Search pace")}
                  info={t("1 = normal. Higher is slower but gets blocked less.")}
                  value={draft.pace ?? 1}
                  minValue={0.2}
                  maxValue={5}
                  step={0.1}
                  steppers
                  onChange={(v) => set({ pace: Number.isFinite(v) ? v : 1 })}
                />
                <NumberInput
                  label={t("Photos per listing")}
                  value={draft.max_photos ?? 20}
                  minValue={0}
                  maxValue={60}
                  steppers
                  onChange={(v) => set({ max_photos: Number.isFinite(v) ? v : 20 })}
                />
              </div>
              <TextInput
                label={t("Chrome location")}
                info={t("Only needed if Chrome is installed in an unusual place.")}
                value={draft.chrome_path || ""}
                onChange={(v) => set({ chrome_path: v })}
                placeholder={t("Detected automatically")}
              />
            </section>
          ) : null}
        </div>
      </Dialog>
    </Modal>
  );
}
