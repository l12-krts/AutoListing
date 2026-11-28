import { AlertDialog, Badge, Button, Checkbox, CopyButton, Dialog, Drawer, Modal, Spinner, Tab, TabList, TabPanel, Tabs } from "krts.ui";
import { RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type { JobSnapshot, LedgerRow, LogEntry } from "../lib/types";
import { useApp } from "./AppContext";

const levelColor: Record<string, string> = { ERROR: "text-danger", WARNING: "text-warning", INFO: "text-fg", DEBUG: "text-fg-subtle" };

function LogView({ logs }: { logs: LogEntry[] }) {
  const { t } = useT();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [logs.length]);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex justify-end">
        <CopyButton
          size="xs"
          variant="ghost"
          label={t("Copy log")}
          copiedLabel={t("Copied")}
          value={() => logs.map((l) => `${l.time} ${l.level} ${l.logger}: ${l.message}`).join("\n")}
        />
      </div>
      <div className="h-[62vh] overflow-auto rounded-[10px] bg-surface p-3 font-mono text-xs">
        {logs.length === 0 ? <span className="text-fg-subtle">{t("No log lines yet.")}</span> : null}
        {logs.map((l, i) => (
          <div key={i} className={`whitespace-pre-wrap ${levelColor[l.level] || ""}`}>
            <span className="text-fg-subtle">{l.time.slice(11, 19)}</span> {l.level.padEnd(7)}{" "}
            <span className="text-fg-subtle">{l.logger.replace("autolisting.", "")}</span> {l.message}
          </div>
        ))}
        <div ref={end} />
      </div>
    </div>
  );
}

function LedgerView() {
  const { showError, settings } = useApp();
  const { t, tx } = useT();
  const [rows, setRows] = useState<LedgerRow[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [confirm, setConfirm] = useState(false);
  const [busy, setBusy] = useState(false);
  const [messages, setMessages] = useState<Record<number, string>>({});

  const load = useCallback(async () => {
    try {
      setRows(await api.ledger());
    } catch (err) {
      showError(err);
    }
  }, [showError]);
  useEffect(() => {
    load();
  }, [load]);

  const remove = async () => {
    setBusy(true);
    try {
      const res = await api.deleteCreated([...picked]);
      setMessages(Object.fromEntries(res.map((r) => [r.id, `${r.ok ? "✓" : "✗"} ${tx(r.message)}`])));
      setPicked(new Set());
      await load();
    } catch (err) {
      showError(err);
    } finally {
      setBusy(false);
    }
  };

  if (!rows) return <Spinner size={18} />;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-fg-muted">
        {t("Everything AutoListing created or updated in the CRM. Deleting here removes only listings it created, never anything else.")}
      </p>
      <div className="flex items-center gap-2">
        <Button size="xs" variant="ghost" onPress={load} startContent={<RefreshCw className="size-3.5" />}>
          {t("Refresh")}
        </Button>
        <Button
          size="xs"
          variant="danger"
          isDisabled={picked.size === 0}
          isPending={busy}
          onPress={() => setConfirm(true)}
          startContent={<Trash2 className="size-3.5" />}
        >
          {picked.size ? t("Delete {n} from CRM", { n: picked.size }) : t("Delete from CRM")}
        </Button>
      </div>
      <div className="flex flex-col divide-y divide-line-subtle">
        {rows.length === 0 ? <span className="py-4 text-sm text-fg-muted">{t("Nothing created yet.")}</span> : null}
        {rows.map((r) => (
          <div key={r.id} className="flex items-start gap-3 py-2 text-sm">
            <Checkbox
              aria-label={t("Select record {id}", { id: r.id })}
              isDisabled={r.action === "updated"}
              isSelected={picked.has(r.id)}
              onChange={(on) => {
                const next = new Set(picked);
                if (on) next.add(r.id);
                else next.delete(r.id);
                setPicked(next);
              }}
            />
            <div className="min-w-0 flex-1">
              <div className="font-medium">{r.summary}</div>
              <div className="text-xs text-fg-muted">
                {r.crm_listing_code ? t("Listing {code}", { code: r.crm_listing_code }) : t("No listing")}
                {r.crm_customer_id
                  ? ` · ${t("contact #{id}", { id: r.crm_customer_id })} ${r.customer_created ? t("(created)") : t("(existing)")}`
                  : ""}
                {` · ${t("{n} photos", { n: r.photos })} · ${new Date(r.created_at).toLocaleString()}`}
              </div>
              {messages[r.id] ? <div className="text-xs">{messages[r.id]}</div> : null}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {r.test_run ? <Badge tone="warning">{t("test")}</Badge> : null}
              <Badge tone={r.status === "submitted" || r.status === "updated" ? "success" : r.status === "failed" ? "danger" : "neutral"}>
                {t(r.status)}
              </Badge>
              {r.crm_listing_code && settings ? (
                <Button size="xs" variant="ghost" onPress={() => openExternal(`${settings.crm_base_url}/panel/edit/${r.crm_listing_code}`)}>
                  {t("Open")}
                </Button>
              ) : null}
            </div>
          </div>
        ))}
      </div>

      <Modal isOpen={confirm} onOpenChange={setConfirm} size="sm">
        <AlertDialog
          title={t("Delete from the CRM?")}
          variant="danger"
          confirmLabel={t("Delete")}
          cancelLabel={t("Cancel")}
          onConfirm={() => {
            void remove(); // closes right away; the Delete button shows the progress
          }}
        >
          <p className="text-[15px] leading-relaxed text-fg-muted">
            {t("{n} listing(s) created by AutoListing will be deleted from the CRM, together with the owner contacts AutoListing created for them. Contacts that already existed are kept.", { n: picked.size })}
          </p>
        </AlertDialog>
      </Modal>
    </div>
  );
}

interface Props {
  logs: LogEntry[];
  job: JobSnapshot | null;
}

export function DevPanel({ logs, job }: Props) {
  const { devPanelOpen, setDevPanelOpen } = useApp();
  const { t } = useT();
  const [globalLogs, setGlobalLogs] = useState<LogEntry[]>([]);

  useEffect(() => {
    if (devPanelOpen && logs.length === 0) api.logs().then(setGlobalLogs).catch(() => undefined);
  }, [devPanelOpen, logs.length]);

  return (
    <Drawer isOpen={devPanelOpen} onOpenChange={setDevPanelOpen} side="right" className="w-[min(680px,94vw)]" isDismissable>
      <Dialog title={t("Developer")} className="min-h-full">
        <Tabs>
          <TabList aria-label={t("Developer tools")} variant="underline">
            <Tab id="log">{t("Live log")}</Tab>
            <Tab id="ledger">{t("Created in CRM")}</Tab>
            <Tab id="job">{t("Job")}</Tab>
          </TabList>
          <TabPanel id="log">
            <LogView logs={logs.length ? logs : globalLogs} />
          </TabPanel>
          <TabPanel id="ledger">
            <LedgerView />
          </TabPanel>
          <TabPanel id="job">
            <pre className="h-[62vh] overflow-auto rounded-[10px] bg-surface p-3 font-mono text-xs">
              {job ? JSON.stringify({ ...job, listings: `${job.listings.length} listings` }, null, 2) : t("No job yet.")}
            </pre>
          </TabPanel>
        </Tabs>
      </Dialog>
    </Drawer>
  );
}
