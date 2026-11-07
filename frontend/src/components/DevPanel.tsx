import { Button, Checkbox, Chip, Drawer, Modal, Spinner, Tabs } from "@heroui/react";
import { Copy, RefreshCw, Trash2 } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { copyText, openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type { JobSnapshot, LedgerRow, LogEntry } from "../lib/types";
import { useApp } from "./AppContext";

const levelColor: Record<string, string> = { ERROR: "text-danger", WARNING: "text-warning", INFO: "text-foreground", DEBUG: "text-muted" };

function LogView({ logs }: { logs: LogEntry[] }) {
  const { t } = useT();
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => {
    end.current?.scrollIntoView({ block: "end" });
  }, [logs.length]);
  return (
    <div className="flex flex-col gap-2">
      <div className="flex justify-end">
        <Button size="sm" variant="ghost" onPress={() => copyText(logs.map((l) => `${l.time} ${l.level} ${l.logger}: ${l.message}`).join("\n"))}>
          <Copy className="size-3.5" />
          {t("Copy log")}
        </Button>
      </div>
      <div className="h-[60vh] overflow-auto rounded-lg bg-default p-3 font-mono text-xs">
        {logs.length === 0 ? <span className="text-muted">{t("No log lines yet.")}</span> : null}
        {logs.map((l, i) => (
          <div key={i} className={`whitespace-pre-wrap ${levelColor[l.level] || ""}`}>
            <span className="text-muted">{l.time.slice(11, 19)}</span> {l.level.padEnd(7)} <span className="text-muted">{l.logger.replace("autolisting.", "")}</span> {l.message}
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
    setConfirm(false);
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

  if (!rows) return <Spinner />;
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm text-muted">
        {t("Everything AutoListing created or updated in the CRM. Deleting here removes only listings it created, never anything else.")}
      </p>
      <div className="flex items-center gap-2">
        <Button size="sm" variant="ghost" onPress={load}>
          <RefreshCw className="size-3.5" />
          {t("Refresh")}
        </Button>
        <Button size="sm" variant="danger" isDisabled={picked.size === 0} isPending={busy} onPress={() => setConfirm(true)}>
          <Trash2 className="size-3.5" />
          {picked.size ? t("Delete {n} from CRM", { n: picked.size }) : t("Delete from CRM")}
        </Button>
      </div>
      <div className="flex flex-col divide-y divide-separator">
        {rows.length === 0 ? <span className="py-4 text-sm text-muted">{t("Nothing created yet.")}</span> : null}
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
            >
              <Checkbox.Content>
                <Checkbox.Control>
                  <Checkbox.Indicator />
                </Checkbox.Control>
              </Checkbox.Content>
            </Checkbox>
            <div className="min-w-0 flex-1">
              <div className="font-medium">{r.summary}</div>
              <div className="text-xs text-muted">
                {r.crm_listing_code ? t("Listing {code}", { code: r.crm_listing_code }) : t("No listing")}
                {r.crm_customer_id
                  ? ` · ${t("contact #{id}", { id: r.crm_customer_id })} ${r.customer_created ? t("(created)") : t("(existing)")}`
                  : ""}
                {` · ${t("{n} photos", { n: r.photos })} · ${new Date(r.created_at).toLocaleString()}`}
              </div>
              {messages[r.id] ? <div className="text-xs">{messages[r.id]}</div> : null}
            </div>
            <div className="flex shrink-0 items-center gap-1">
              {r.test_run ? <Chip size="sm" color="warning" variant="soft">{t("test")}</Chip> : null}
              <Chip size="sm" color={r.status === "submitted" || r.status === "updated" ? "success" : r.status === "failed" ? "danger" : "default"} variant="soft">
                {t(r.status)}
              </Chip>
              {r.crm_listing_code && settings ? (
                <Button size="sm" variant="ghost" onPress={() => openExternal(`${settings.crm_base_url}/panel/edit/${r.crm_listing_code}`)}>
                  {t("Open")}
                </Button>
              ) : null}
            </div>
          </div>
        ))}
      </div>

      <Modal.Backdrop isOpen={confirm} onOpenChange={setConfirm}>
        <Modal.Container size="sm">
          <Modal.Dialog>
            <Modal.Header>
              <Modal.Icon className="bg-danger-soft text-danger">
                <Trash2 className="size-5" />
              </Modal.Icon>
              <Modal.Heading>{t("Delete from the CRM?")}</Modal.Heading>
            </Modal.Header>
            <Modal.Body>
              <p>
                {t("{n} listing(s) created by AutoListing will be deleted from the CRM, together with the owner contacts AutoListing created for them. Contacts that already existed are kept.", { n: picked.size })}
              </p>
            </Modal.Body>
            <Modal.Footer>
              <Button slot="close" variant="secondary">
                {t("Cancel")}
              </Button>
              <Button variant="danger" onPress={remove}>
                {t("Delete")}
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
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
    <Drawer.Backdrop isOpen={devPanelOpen} onOpenChange={setDevPanelOpen}>
      <Drawer.Content placement="right">
        <Drawer.Dialog className="w-[min(680px,92vw)]">
          <Drawer.CloseTrigger />
          <Drawer.Header>
            <Drawer.Heading>{t("Developer")}</Drawer.Heading>
          </Drawer.Header>
          <Drawer.Body>
            <Tabs>
              <Tabs.ListContainer>
                <Tabs.List aria-label={t("Developer tools")}>
                  <Tabs.Tab id="log">
                    {t("Live log")}
                    <Tabs.Indicator />
                  </Tabs.Tab>
                  <Tabs.Tab id="ledger">
                    {t("Created in CRM")}
                    <Tabs.Indicator />
                  </Tabs.Tab>
                  <Tabs.Tab id="job">
                    {t("Job")}
                    <Tabs.Indicator />
                  </Tabs.Tab>
                </Tabs.List>
              </Tabs.ListContainer>
              <Tabs.Panel id="log" className="pt-3">
                <LogView logs={logs.length ? logs : globalLogs} />
              </Tabs.Panel>
              <Tabs.Panel id="ledger" className="pt-3">
                <LedgerView />
              </Tabs.Panel>
              <Tabs.Panel id="job" className="pt-3">
                <pre className="h-[60vh] overflow-auto rounded-lg bg-default p-3 text-xs">
                  {job ? JSON.stringify({ ...job, listings: `${job.listings.length} listings` }, null, 2) : t("No job yet.")}
                </pre>
              </Tabs.Panel>
            </Tabs>
          </Drawer.Body>
        </Drawer.Dialog>
      </Drawer.Content>
    </Drawer.Backdrop>
  );
}
