import { Button, Dialog, Modal } from "krts.ui";
import { Download, FolderOpen } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import { useT } from "../../lib/i18n";
import type { FullExportTask } from "../../lib/types";
import { useApp } from "../AppContext";
import { Callout, TextInput } from "../ui";

const MIN_PASSWORD = 4; // the backend's full_export.MIN_PASSWORD
const POLL_MS = 700;

interface Props {
  isOpen: boolean;
  /** The listings to export: empty = every listing of the last search. */
  ids: number[];
  count: number;
  onClose: () => void;
}

export function fileSize(bytes: number): string {
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  if (bytes < 1024 ** 3) return `${(bytes / 1024 ** 2).toFixed(1)} MB`;
  return `${(bytes / 1024 ** 3).toFixed(2)} GB`;
}

/** Every field, the owner contact, agents, notes and photos of the chosen listings in one password-protected .alx file. */
export function FullExportDialog({ isOpen, ids, count, onClose }: Props) {
  const { t, tn, tx, lang } = useT();
  const { showError } = useApp();
  const [password, setPassword] = useState("");
  const [confirm, setConfirm] = useState("");
  const [task, setTask] = useState<FullExportTask | null>(null);
  const [starting, setStarting] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedTo, setSavedTo] = useState<string | null>(null); // "" = handed to the browser's downloads

  // On open: an export still running (the dialog was closed meanwhile) is shown; otherwise a new one is set up.
  useEffect(() => {
    if (!isOpen) return;
    setPassword("");
    setConfirm("");
    setTask(null);
    setSavedTo(null);
    api
      .bulkFullExportState()
      .then((s) => setTask(s && s.state === "running" ? s : null))
      .catch(() => undefined);
  }, [isOpen]);

  const running = task?.state === "running";
  useEffect(() => {
    if (!isOpen || !running) return;
    const timer = window.setInterval(() => {
      api
        .bulkFullExportState()
        .then((s) => s && setTask(s))
        .catch(() => undefined);
    }, POLL_MS);
    return () => window.clearInterval(timer);
  }, [isOpen, running]);

  const tooShort = password.length < MIN_PASSWORD;
  const mismatch = confirm.length > 0 && confirm !== password;
  const ready = !tooShort && confirm === password;

  const start = async () => {
    setStarting(true);
    try {
      setSavedTo(null);
      setTask(await api.bulkFullExport(ids, password, lang));
    } catch (err) {
      showError(err);
    } finally {
      setStarting(false);
    }
  };

  const cancel = async () => {
    try {
      const s = await api.bulkFullExportCancel();
      if (s) setTask(s);
    } catch (err) {
      showError(err);
    }
  };

  const download = async () => {
    if (!task) return;
    setSaving(true);
    try {
      const saved = await api.saveFullExport(task.file_name);
      if (saved !== null) setSavedTo(saved);
    } catch (err) {
      showError(err);
    } finally {
      setSaving(false);
    }
  };

  const share = task && task.total ? task.done / task.total : 0;

  return (
    <Modal isOpen={isOpen} onOpenChange={(open) => !open && onClose()} size="md">
      <Dialog
        title={t("Full export")}
        description={tn(task?.total ?? count, "{n} listing: every field, the owner contact, agents, notes and photos.", "{n} listings: every field, the owner contact, agents, notes and photos.")}
        footer={(close) => (
          <div className="flex w-full justify-end gap-2">
            {running ? (
              <Button size="sm" variant="secondary" onPress={cancel}>
                {t("Stop export")}
              </Button>
            ) : (
              <Button size="sm" variant="secondary" onPress={close}>
                {task ? t("Close") : t("Cancel")}
              </Button>
            )}
            {task?.state === "done" ? (
              <Button size="sm" variant="primary" isPending={saving} onPress={download} startContent={<Download className="size-4" />}>
                {savedTo !== null ? t("Save again") : t("Save .alx")}
              </Button>
            ) : !task || task.state !== "running" ? (
              <Button size="sm" variant="primary" isDisabled={!ready} isPending={starting} onPress={start}>
                {task ? t("Export again") : t("Start export")}
              </Button>
            ) : null}
          </div>
        )}
      >
        {!task || (task.state !== "running" && task.state !== "done") ? (
          <div className="flex flex-col gap-3">
            {task?.state === "cancelled" ? <Callout tone="neutral" title={t("The export was stopped.")} /> : null}
            {task?.state === "error" ? <Callout tone="danger" title={t("The export failed.")}>{tx(task.message)}</Callout> : null}
            <TextInput
              label={t("File password")}
              info={t("The .alx file is a zip archive encrypted with AES-256. Any program that opens encrypted zips (7-Zip, WinRAR, most zip libraries) opens it with this password. Inside: manifest.json, and per listing a listing.json and its photos (the compressed copies the CRM serves, not the uploaded originals). The password is not saved: without it the file cannot be opened.")}
              type="password"
              autoComplete="new-password"
              value={password}
              onChange={setPassword}
              autoFocus
            />
            <TextInput
              label={t("Repeat the password")}
              type="password"
              autoComplete="new-password"
              value={confirm}
              onChange={setConfirm}
              isInvalid={mismatch}
            />
            {password && tooShort ? (
              <p className="text-[13px] text-fg-muted">{t("At least {n} characters.", { n: MIN_PASSWORD })}</p>
            ) : mismatch ? (
              <p className="text-[13px] text-danger">{t("The passwords differ.")}</p>
            ) : null}
          </div>
        ) : (
          <div className="flex flex-col gap-3">
            <div className="h-2 overflow-hidden rounded-full bg-surface-pressed" role="progressbar" aria-valuemin={0} aria-valuemax={task.total} aria-valuenow={task.done}>
              <div
                className="h-full origin-left bg-primary transition-transform duration-300 ease-linear"
                style={{ transform: `scaleX(${task.state === "done" ? 1 : share})` }}
              />
            </div>
            <p className="text-sm tabular-nums text-fg-muted">
              {t("{done} of {total} listings", { done: task.done, total: task.total })} · {tn(task.photos, "{n} photo", "{n} photos")} ·{" "}
              {fileSize(task.state === "done" ? task.size : task.bytes)}
            </p>
            {task.state === "done" ? (
              <Callout tone="success" title={task.file_name}>
                {task.failed ? tn(task.failed, "{n} listing could not be read and is not in the file.", "{n} listings could not be read and are not in the file.") : savedTo === null ? t("Ready to save.") : null}
              </Callout>
            ) : null}
            {savedTo ? (
              <Callout
                tone="neutral"
                title={t("Saved")}
                action={
                  api.canShowInFolder() ? (
                    <Button size="xs" variant="ghost" onPress={() => api.showInFolder(savedTo)} startContent={<FolderOpen className="size-3.5" />}>
                      {t("Show in folder")}
                    </Button>
                  ) : null
                }
              >
                <span className="break-all">{savedTo}</span>
              </Callout>
            ) : null}
            {task.problems.length ? (
              <div className="flex max-h-48 flex-col gap-1 overflow-y-auto rounded-[10px] border border-line-subtle px-3 py-2 text-[13px]">
                {task.problems.map((p, i) => (
                  <div key={i} className="flex gap-2">
                    <span className="shrink-0 font-medium tabular-nums">{p.code}</span>
                    <span className="min-w-0 break-words text-fg-muted">{tx(p.error)}</span>
                  </div>
                ))}
              </div>
            ) : null}
          </div>
        )}
      </Dialog>
    </Modal>
  );
}
