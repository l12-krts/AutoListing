import { Button, ProgressBar, Spinner } from "krts.ui";
import { CircleCheck } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import { api } from "../lib/api";
import { salutation } from "../lib/format";
import { useT } from "../lib/i18n";
import type { NameModelStatus, NameTryResult } from "../lib/types";
import { useApp } from "./AppContext";
import { Callout, SectionTitle, TextInput } from "./ui";

const mb = (bytes: number) => Math.round(bytes / 1_000_000);

/** Settings section: download / remove the small AI model that writes owner names in Greek, and try it. */
export function NameModelSettings() {
  const { showError } = useApp();
  const { t, tx } = useT();
  const [status, setStatus] = useState<NameModelStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState("");
  const [trying, setTrying] = useState(false);
  const [result, setResult] = useState<NameTryResult | null>(null);

  const load = useCallback(() => api.nameModel().then(setStatus).catch(showError), [showError]);
  useEffect(() => {
    load();
  }, [load]);

  const working = status?.state === "downloading" || status?.state === "verifying";
  useEffect(() => {
    if (!working) return;
    const timer = window.setInterval(() => api.nameModel().then(setStatus).catch(() => undefined), 1000);
    return () => window.clearInterval(timer);
  }, [working]);

  const act = async (call: () => Promise<NameModelStatus>) => {
    setBusy(true);
    try {
      setStatus(await call());
      setResult(null);
    } catch (err) {
      showError(err);
    } finally {
      setBusy(false);
    }
  };

  const tryName = async () => {
    if (!name.trim()) return;
    setTrying(true);
    try {
      setResult(await api.tryName(name));
    } catch (err) {
      showError(err);
    } finally {
      setTrying(false);
    }
  };

  if (!status) return <Spinner size={16} />;
  const size = mb(status.size);

  return (
    <div className="flex flex-col gap-3">
      <SectionTitle
        info={t("A small AI model writes owners' names in Greek (georgios → ΓΕΩΡΓΙΟΣ) and picks Κύριε or Κυρία for new contacts. It runs on this computer, nothing is sent anywhere.")}
      >
        {t("Owner names")}
      </SectionTitle>

      {status.state === "ready" ? (
        <div className="flex flex-wrap items-center justify-between gap-2">
          <span className="flex items-center gap-2 text-sm">
            <CircleCheck className="size-4 text-success" />
            {t("Model ready: {model}", { model: status.model })}
          </span>
          <Button size="xs" variant="ghost" onPress={() => act(api.removeNameModel)} isPending={busy}>
            {t("Remove model")}
          </Button>
        </div>
      ) : working ? (
        <div className="flex flex-col gap-2">
          <ProgressBar
            aria-label={t("Downloading the model")}
            value={status.state === "verifying" ? status.size : status.downloaded}
            maxValue={status.size}
          />
          <div className="flex items-center justify-between gap-2 text-sm text-fg-muted tabular-nums">
            <span>
              {status.state === "verifying"
                ? t("Checking the download…")
                : t("Downloading… {done} of {total} MB", { done: mb(status.downloaded), total: size })}
            </span>
            <Button size="xs" variant="ghost" onPress={() => act(api.removeNameModel)} isPending={busy}>
              {t("Cancel")}
            </Button>
          </div>
        </div>
      ) : (
        <div className="flex flex-col gap-2">
          {status.state === "error" && status.error ? (
            <Callout tone="danger" title={tx(status.error.message)}>
              {status.error.hint ? tx(status.error.hint) : null}
            </Callout>
          ) : null}
          <div className="flex flex-wrap items-center justify-between gap-2">
            <span className="text-sm text-fg-muted">
              {t("Without it, Greeklish names stay in Latin letters and the salutation is often Άνευ.")}
            </span>
            <Button size="sm" variant="secondary" onPress={() => act(api.downloadNameModel)} isPending={busy}>
              {status.downloaded > 0 ? t("Resume download") : t("Download model ({size} MB)", { size })}
            </Button>
          </div>
        </div>
      )}

      <div className="flex items-end gap-2">
        <TextInput
          label={t("Try a name")}
          value={name}
          onChange={setName}
          placeholder="georgios ioannou"
          onKeyDown={(e) => e.key === "Enter" && tryName()}
          className="flex-1"
        />
        <Button size="sm" variant="secondary" onPress={tryName} isPending={trying} isDisabled={!name.trim()}>
          {t("Try")}
        </Button>
      </div>
      {result ? (
        <p className="text-[13px] text-fg-muted">
          <span className="font-medium text-fg">
            {salutation(result.gender)} · {[result.lastname, result.name].filter(Boolean).join(" ")}
          </span>{" "}
          <code className="font-mono text-xs">{JSON.stringify({ name: result.name, lastname: result.lastname, gender: result.gender })}</code>
          {result.source === "rules" ? ` (${t("without the model")})` : null}
        </p>
      ) : null}
    </div>
  );
}
