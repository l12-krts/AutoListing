import { Alert, Button, Description, Input, Label, Modal, NumberField, Separator, Switch, TextField } from "@heroui/react";
import { CircleCheck, CircleX, Settings as SettingsIcon } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { Settings } from "../lib/types";
import { useApp } from "./AppContext";
import { NameModelSettings } from "./NameModelSettings";

type TestResult = Awaited<ReturnType<typeof api.testSettings>>;

function SwitchRow({ label, description, isSelected, onChange }: { label: string; description: string; isSelected: boolean; onChange: (v: boolean) => void }) {
  return (
    <Switch isSelected={isSelected} onChange={onChange}>
      <Switch.Control>
        <Switch.Thumb />
      </Switch.Control>
      <Switch.Content>
        <Label>{label}</Label>
        <Description>{description}</Description>
      </Switch.Content>
    </Switch>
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
    <Modal.Backdrop isOpen={settingsOpen} onOpenChange={setSettingsOpen}>
      <Modal.Container size="md" scroll="inside">
        <Modal.Dialog>
          <Modal.CloseTrigger />
          <Modal.Header>
            <Modal.Icon className="bg-default text-foreground">
              <SettingsIcon className="size-5" />
            </Modal.Icon>
            <Modal.Heading>{t("Settings")}</Modal.Heading>
          </Modal.Header>
          <Modal.Body className="flex flex-col gap-4">
            <h3 className="font-medium">React Real Estate CRM</h3>
            <TextField value={draft.crm_base_url || ""} onChange={(v) => set({ crm_base_url: v })} fullWidth>
              <Label>{t("CRM address")}</Label>
              <Input placeholder="https://www.reactestate.gr" />
            </TextField>
            <div className="grid gap-4 sm:grid-cols-2">
              <TextField value={draft.crm_username || ""} onChange={(v) => set({ crm_username: v })} fullWidth>
                <Label>{t("Username")}</Label>
                <Input autoComplete="username" />
              </TextField>
              <TextField value={draft.crm_password || ""} onChange={(v) => set({ crm_password: v })} fullWidth>
                <Label>{t("Password")}</Label>
                <Input type="password" autoComplete="current-password" placeholder={settings?.crm_password_set ? t("•••••••• (saved)") : ""} />
                <Description>{t("Stored only on this computer.")}</Description>
              </TextField>
            </div>

            {result ? (
              <div className="flex flex-col gap-2">
                <Alert status={result.crm.ok ? "success" : "danger"}>
                  <Alert.Indicator>{result.crm.ok ? <CircleCheck /> : <CircleX />}</Alert.Indicator>
                  <Alert.Content>
                    <Alert.Title>{result.crm.ok ? t("Connected to the CRM as {user}", { user: result.crm.user }) : t("Could not sign in to the CRM")}</Alert.Title>
                    {!result.crm.ok ? <Alert.Description>{tx(result.crm.error?.hint) || tx(result.crm.error?.message)}</Alert.Description> : null}
                  </Alert.Content>
                </Alert>
                <Alert status={result.chrome.ok ? "success" : "danger"}>
                  <Alert.Indicator>{result.chrome.ok ? <CircleCheck /> : <CircleX />}</Alert.Indicator>
                  <Alert.Content>
                    <Alert.Title>{result.chrome.ok ? t("Google Chrome {version} found", { version: result.chrome.version ?? "" }) : t("Google Chrome was not found")}</Alert.Title>
                    {!result.chrome.ok ? <Alert.Description>{tx(result.chrome.error?.hint)}</Alert.Description> : null}
                  </Alert.Content>
                </Alert>
              </div>
            ) : null}

            <Separator />
            {settingsOpen ? <NameModelSettings /> : null}

            <Separator />
            <SwitchRow
              label={t("Greek interface")}
              description={t("Show the app in Greek. You can also switch with the ΕΛ/EN button at the top.")}
              isSelected={lang === "el"}
              onChange={(on) => setLang(on ? "el" : "en")}
            />
            <SwitchRow
              label={t("Developer mode")}
              description={t("Shows logs, raw data and tools behind the scenes (Ctrl+Shift+D).")}
              isSelected={devMode}
              onChange={setDevMode}
            />

            {devMode ? (
              <div className="flex flex-col gap-4 rounded-xl bg-default p-4">
                <h3 className="font-medium">{t("Advanced")}</h3>
                <SwitchRow
                  label={t("Dry run")}
                  description={t("Prepare everything but never send anything to the CRM.")}
                  isSelected={!!draft.dry_run}
                  onChange={(v) => set({ dry_run: v })}
                />
                <SwitchRow
                  label={t("Show the search browser")}
                  description={t("Let the Chrome window that reads the sites be visible.")}
                  isSelected={!!draft.show_browser}
                  onChange={(v) => set({ show_browser: v })}
                />
                <div className="grid gap-4 sm:grid-cols-2">
                  <NumberField value={draft.pace ?? 1} minValue={0.2} maxValue={5} step={0.1} onChange={(v) => set({ pace: Number.isFinite(v) ? v : 1 })}>
                    <Label>{t("Search pace")}</Label>
                    <NumberField.Group>
                      <NumberField.DecrementButton />
                      <NumberField.Input />
                      <NumberField.IncrementButton />
                    </NumberField.Group>
                    <Description>{t("1 = normal. Higher is slower but gets blocked less.")}</Description>
                  </NumberField>
                  <NumberField value={draft.max_photos ?? 20} minValue={0} maxValue={60} onChange={(v) => set({ max_photos: Number.isFinite(v) ? v : 20 })}>
                    <Label>{t("Photos per listing")}</Label>
                    <NumberField.Group>
                      <NumberField.DecrementButton />
                      <NumberField.Input />
                      <NumberField.IncrementButton />
                    </NumberField.Group>
                  </NumberField>
                </div>
                <TextField value={draft.chrome_path || ""} onChange={(v) => set({ chrome_path: v })} fullWidth>
                  <Label>{t("Chrome location")}</Label>
                  <Input placeholder={t("Detected automatically")} />
                  <Description>{t("Only needed if Chrome is installed in an unusual place.")}</Description>
                </TextField>
              </div>
            ) : null}
          </Modal.Body>
          <Modal.Footer>
            <Button variant="secondary" onPress={() => save(true)} isPending={testing} isDisabled={saving && !testing}>
              {t("Save & test")}
            </Button>
            <Button onPress={() => save(false)} isPending={saving && !testing}>
              {t("Save")}
            </Button>
          </Modal.Footer>
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
