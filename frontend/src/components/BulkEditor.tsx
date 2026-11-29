import { Badge, Button, Checkbox, CheckboxGroup, ChevronDownIcon, cn, DialogTrigger, focusRing, Popover, Spinner } from "krts.ui";
import { Archive, CircleDot, Contact, Euro, FileSpreadsheet, Headset, Search, Signpost, SlidersHorizontal, Trash2, UserCog } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { Button as RACButton, Dialog as RACDialog } from "react-aria-components";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { BulkCell, BulkFilters, BulkKind, BulkMeta, BulkOperation, BulkRow, BulkSearchResult, BulkTask } from "../lib/types";
import { AreaPicker } from "./AreaPicker";
import { useApp } from "./AppContext";
import { ColumnPicker } from "./bulk/ColumnPicker";
import { PAGE, saveFile, useReading } from "./bulk/common";
import { FieldEditor, newRow, rowReady, toEdits, type EditRow } from "./bulk/FieldEditor";
import { FullExportDialog } from "./bulk/FullExportDialog";
import { PreviewDialog } from "./bulk/PreviewDialog";
import { ResultsTable } from "./bulk/ResultsTable";
import { RangeField } from "./RangeField";
import { Callout, Choice, NumberInput, OptionCards, Panel, TextInput } from "./ui";

const ANY = "any";
const COLUMNS_KEY = "autolisting.bulkColumns";

const EMPTY_FILTERS: BulkFilters = { statuses: [], areas: [], limit: 1000 };

function loadColumns(fallback: string[], known: Set<string>): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(COLUMNS_KEY) || "null");
    if (Array.isArray(saved)) {
      const valid = saved.filter((k) => typeof k === "string" && known.has(k));
      if (valid.length) return valid;
    }
  } catch {
    /* ignore */
  }
  return fallback;
}

/** Statuses as a compact multi-select: a button that opens a checklist. */
function StatusFilter({ meta, value, onChange }: { meta: BulkMeta | null; value: number[]; onChange: (ids: number[]) => void }) {
  const { t, tn } = useT();
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <span className="text-[13px] font-medium text-fg-muted">{t("Status")}</span>
      <DialogTrigger>
        <RACButton
          className={cn(
            "group flex h-9 w-full items-center justify-between gap-2 rounded-control border border-line bg-surface px-3 text-left text-sm text-fg shadow-control",
            "transition-[border-color,background-color] duration-150 ease-out hover:border-line-strong pressed:bg-surface-hover",
            focusRing,
          )}
        >
          <span className={cn("truncate", value.length ? "" : "text-fg-subtle")}>
            {value.length ? tn(value.length, "{n} status", "{n} statuses") : t("Any status")}
          </span>
          <ChevronDownIcon size={16} className="shrink-0 text-fg-muted transition-transform duration-200 ease-out group-aria-expanded:rotate-180" />
        </RACButton>
        <Popover placement="bottom start">
          <RACDialog aria-label={t("Status")} className="flex max-h-80 min-w-64 flex-col gap-2 overflow-auto p-3 outline-none">
            <CheckboxGroup aria-label={t("Status")} value={value.map(String)} onChange={(ids) => onChange(ids.map(Number))} className="gap-2">
              {(meta?.statuses ?? []).map((s) => (
                <Checkbox key={s.id} value={String(s.id)} className="text-sm">
                  {s.name}
                </Checkbox>
              ))}
            </CheckboxGroup>
            {value.length ? (
              <Button size="xs" variant="ghost" onPress={() => onChange([])} className="self-start">
                {t("Clear")}
              </Button>
            ) : null}
          </RACDialog>
        </Popover>
      </DialogTrigger>
    </div>
  );
}

/** Find CRM listings with filters, download them as .xlsx and change many of them at once (preview + confirm). */
export function BulkEditor() {
  const { showError } = useApp();
  const { t, tx, tn, lang } = useT();
  const [meta, setMeta] = useState<BulkMeta | null>(null);
  const [filters, setFilters] = useState<BulkFilters>(EMPTY_FILTERS);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<BulkSearchResult | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [page, setPage] = useState(0);
  const [columns, setColumns] = useState<string[]>([]);
  // Column values read after the search (columns the grid rows lack, or columns added later): id → column → value.
  const [extra, setExtra] = useState<Record<number, Record<string, BulkCell>>>({});
  const [loadingValues, setLoadingValues] = useState(false);
  const valuesSeq = useRef(0);
  const [exporting, setExporting] = useState(false);
  const [fullExport, setFullExport] = useState(false);
  const [op, setOp] = useState<BulkOperation>({ kind: "price", price_mode: "percent" });
  const [editRows, setEditRows] = useState<EditRow[]>(() => [newRow()]);
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<{ token: string; changes: BulkChangeList } | null>(null);
  const [previewKind, setPreviewKind] = useState<BulkKind>("price");
  const [applying, setApplying] = useState(false);
  const [task, setTask] = useState<BulkTask | null>(null);

  useEffect(() => {
    api
      .bulkMeta()
      .then((m) => {
        setMeta(m);
        setColumns(loadColumns(m.default_columns, new Set(m.fields.filter((f) => f.column).map((f) => f.key))));
      })
      .catch(showError);
    api.bulkTask().then((t) => t && setTask(t)).catch(() => undefined);
  }, [showError]);

  useEffect(() => {
    try {
      if (columns.length) localStorage.setItem(COLUMNS_KEY, JSON.stringify(columns));
    } catch {
      /* ignore */
    }
  }, [columns]);

  // A running batch is followed until it ends.
  useEffect(() => {
    if (task?.state !== "running") return;
    const timer = window.setInterval(() => {
      api.bulkTask().then((next) => next && setTask(next)).catch(() => undefined);
    }, 1000);
    return () => window.clearInterval(timer);
  }, [task?.state]);

  // Values are written in the chosen language ("Ναι" / "Yes"): read them again after a switch.
  useEffect(() => setExtra({}), [lang]);

  const set = (patch: Partial<BulkFilters>) => setFilters((f) => ({ ...f, ...patch }));
  const setOperation = (patch: Partial<BulkOperation>) => setOp((o) => ({ ...o, ...patch }));

  const search = async () => {
    setSearching(true);
    try {
      const res = await api.bulkSearch({ ...filters, columns, lang });
      setResult(res);
      setExtra({});
      setSelected(new Set(res.rows.map((r) => r._id)));
      setPage(0);
    } catch (err) {
      showError(err);
    } finally {
      setSearching(false);
    }
  };

  const rows = useMemo(() => result?.rows ?? [], [result]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const visible = useMemo(() => rows.slice(page * PAGE, page * PAGE + PAGE), [rows, page]);
  const cell = (row: BulkRow, c: string): BulkCell | undefined =>
    c in row ? row[c] : extra[row._id] && c in extra[row._id] ? extra[row._id][c] : undefined;

  // The visible page's missing values (detail columns, or columns added after the search), read page by page.
  const columnsKey = columns.join("|");
  useEffect(() => {
    if (!visible.length || !columns.length) return;
    const missing = (row: BulkRow, c: string) => !(c in row) && !(extra[row._id] && c in extra[row._id]);
    const cols = columns.filter((c) => visible.some((r) => missing(r, c)));
    if (!cols.length) return;
    const ids = visible.filter((r) => cols.some((c) => missing(r, c))).map((r) => r._id);
    const mine = ++valuesSeq.current;
    setLoadingValues(true);
    api
      .bulkValues(ids, cols, lang)
      .then((res) =>
        // Kept even when the user has moved on: the values are still right, and the page may come back.
        setExtra((prev) => {
          const next = { ...prev };
          for (const [id, values] of Object.entries(res)) next[Number(id)] = { ...next[Number(id)], ...values };
          return next;
        }),
      )
      .catch(showError)
      .finally(() => mine === valuesSeq.current && setLoadingValues(false));
    // `extra` is left out on purpose: it is what this effect fills in.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible, columnsKey, lang, showError]);

  const labels = useMemo(() => {
    const map: Record<string, string> = {};
    for (const f of meta?.fields ?? []) map[f.key] = lang === "el" ? f.el : f.en;
    return map;
  }, [meta, lang]);

  const reading = useReading(loadingValues || exporting || previewing);

  const toggle = (id: number, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(id);
    else next.delete(id);
    setSelected(next);
  };
  const togglePage = (on: boolean) => {
    const next = new Set(selected);
    for (const r of visible) {
      if (on) next.add(r._id);
      else next.delete(r._id);
    }
    setSelected(next);
  };

  const exportXlsx = async () => {
    setExporting(true);
    try {
      const ids = selected.size === rows.length ? [] : [...selected];
      const blob = await api.bulkExport(ids, columns, lang);
      saveFile(blob, `${t("listings")}-${new Date().toISOString().slice(0, 10)}.xlsx`);
    } catch (err) {
      showError(err);
    } finally {
      setExporting(false);
    }
  };

  const operation = (): BulkOperation => (op.kind === "fields" ? { kind: "fields", edits: toEdits(editRows) } : op);

  const showPreview = async () => {
    setPreviewing(true);
    try {
      const res = await api.bulkPreview([...selected], operation(), lang);
      setPreviewKind(op.kind);
      setPreview(res);
    } catch (err) {
      showError(err);
    } finally {
      setPreviewing(false);
    }
  };

  const apply = async () => {
    if (!preview) return;
    setApplying(true);
    try {
      const started = await api.bulkApply(preview.token, preview.changes.length);
      setTask(started);
      setPreview(null);
    } catch (err) {
      showError(err);
    } finally {
      setApplying(false);
    }
  };

  const fieldsByKey = useMemo(() => new Map((meta?.fields ?? []).map((f) => [f.key, f])), [meta]);
  const agentOptions = (meta?.agents ?? []).map((a) => ({ id: String(a.id), label: a.name }));
  const kinds = [
    { id: "price", label: t("Price"), icon: <Euro /> },
    { id: "status", label: t("Status"), icon: <CircleDot /> },
    { id: "owner_agent", label: t("Responsible agent"), icon: <UserCog /> },
    { id: "service_agent", label: t("Service agent"), icon: <Headset /> },
    { id: "street", label: t("Street names"), icon: <Signpost /> },
    { id: "contact_name", label: t("Owner names"), icon: <Contact /> },
    { id: "fields", label: t("Other fields"), icon: <SlidersHorizontal /> },
    { id: "delete", label: t("Delete"), icon: <Trash2 />, tone: "danger" as const },
  ];
  const running = task?.state === "running";
  const opReady =
    op.kind === "price"
      ? op.value != null
      : op.kind === "status"
        ? !!op.status_id
        : op.kind === "owner_agent" || op.kind === "service_agent"
          ? !!op.agent_id
          : op.kind === "street"
            ? !!op.find?.trim()
            : op.kind === "contact_name"
              ? !!op.find?.trim() || !!op.office_format
              : op.kind === "fields"
                ? editRows.some((r) => r.field) && editRows.every((r) => !r.field || rowReady(r, fieldsByKey.get(r.field)))
                : true;
  const canPreview = selected.size > 0 && !running && opReady;
  const progress = (r: typeof reading) => (r ? `${r.done} / ${r.total}` : null);

  return (
    <div className="mx-auto flex w-full max-w-6xl flex-col gap-5">
      {meta?.dry_run ? (
        <Callout tone="warning" title={t("Dry run is on")}>
          {t("Changes are only recorded, nothing is sent to the CRM.")}
        </Callout>
      ) : null}

      <Panel
        title={t("Find listings in the CRM")}
        info={t("Find listings in your CRM, download them as an Excel file, or change many of them at once. Every change is shown before it is made.")}
        footer={
          <div className="flex flex-wrap items-end justify-between gap-3">
            <NumberInput
              label={t("At most")}
              info={t("How many listings to bring back at most. More takes longer.")}
              value={filters.limit}
              minValue={100}
              maxValue={10000}
              step={100}
              steppers
              onChange={(v) => set({ limit: Number.isFinite(v) ? v : 1000 })}
              className="w-44"
            />
            <Button variant="primary" size="md" isPending={searching} onPress={search} startContent={<Search className="size-[18px]" />}>
              {t("Search the CRM")}
            </Button>
          </div>
        }
      >
        <AreaPicker value={filters.areas} onChange={(areas) => set({ areas })} />
        <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2 lg:grid-cols-4">
          <Choice
            label={t("Sale or rent")}
            value={filters.transaction ? String(filters.transaction) : ANY}
            options={[
              { id: ANY, label: t("Any") },
              { id: "1", label: t("Sale") },
              { id: "2", label: t("Rent") },
            ]}
            onChange={(id) => set({ transaction: id === ANY ? null : Number(id) })}
          />
          <StatusFilter meta={meta} value={filters.statuses} onChange={(statuses) => set({ statuses })} />
          <Choice
            label={t("Responsible agent")}
            value={filters.agent_id ? String(filters.agent_id) : ANY}
            options={[{ id: ANY, label: t("Any") }, ...agentOptions]}
            onChange={(id) => set({ agent_id: id === ANY ? null : Number(id) })}
          />
          <TextInput
            label={t("Owner name or phone")}
            value={filters.owner || ""}
            onChange={(v) => set({ owner: v || null })}
            placeholder={t("e.g. Παπαδόπουλος or 69…")}
          />
          <RangeField
            label={t("Price (€)")}
            min={filters.price_min}
            max={filters.price_max}
            step={1000}
            onChange={(price_min, price_max) => set({ price_min, price_max })}
          />
          <RangeField label={t("Size (m²)")} min={filters.size_min} max={filters.size_max} onChange={(size_min, size_max) => set({ size_min, size_max })} />
          <div role="group" aria-label={t("Created")} className="flex min-w-0 flex-col gap-1.5">
            <span className="text-[13px] font-medium text-fg-muted">{t("Created")}</span>
            <div className="flex items-center gap-2">
              <TextInput
                aria-label={t("Created from")}
                type="date"
                inputClassName="px-2"
                value={filters.created_from || ""}
                onChange={(v) => set({ created_from: v || null })}
                className="flex-1"
              />
              <span className="text-fg-subtle">–</span>
              <TextInput
                aria-label={t("Created to")}
                type="date"
                inputClassName="px-2"
                value={filters.created_to || ""}
                onChange={(v) => set({ created_to: v || null })}
                className="flex-1"
              />
            </div>
          </div>
          <TextInput
            label={t("Address contains")}
            value={filters.address || ""}
            onChange={(v) => set({ address: v || null })}
            placeholder={t("e.g. Ανοίξεως")}
          />
        </div>
      </Panel>

      {result && meta ? (
        <Panel
          title={<span className="tabular-nums">{tn(rows.length, "{n} listing", "{n} listings")}</span>}
          subtitle={
            result.truncated
              ? t("Showing the first {n} of {total}. Narrow the filters or raise the limit to see the rest.", { n: rows.length, total: result.total })
              : t("{n} selected", { n: selected.size })
          }
          actions={
            <>
              <Button size="sm" variant="ghost" onPress={() => setSelected(new Set(rows.map((r) => r._id)))}>
                {t("Select all")}
              </Button>
              <Button size="sm" variant="ghost" onPress={() => setSelected(new Set())}>
                {t("Select none")}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                isDisabled={!selected.size || exporting}
                onPress={exportXlsx}
                aria-label={exporting ? t("Preparing the file…") : t("Download .xlsx")}
                startContent={exporting ? <Spinner size={14} /> : <FileSpreadsheet className="size-4" />}
              >
                {/* The file needs every chosen detail column of every listing: the button fills up as they are read. */}
                {exporting ? (
                  <>
                    <span
                      aria-hidden
                      className="absolute inset-0 -z-10 origin-left bg-surface-pressed transition-transform duration-300 ease-linear"
                      style={{ transform: `scaleX(${reading ? reading.done / reading.total : 0})` }}
                    />
                    <span className="tabular-nums">{reading ? t("Reading {progress}", { progress: progress(reading) }) : t("Preparing…")}</span>
                  </>
                ) : (
                  t("Download .xlsx")
                )}
              </Button>
              <Button
                size="sm"
                variant="secondary"
                isDisabled={!selected.size}
                onPress={() => setFullExport(true)}
                startContent={<Archive className="size-4" />}
              >
                {t("Full export")}
              </Button>
            </>
          }
        >
          <ColumnPicker meta={meta} value={columns} onChange={setColumns} />
          <ResultsTable
            columns={columns}
            labels={labels}
            rows={visible}
            cell={cell}
            selected={selected}
            onToggle={toggle}
            onTogglePage={togglePage}
            loading={loadingValues}
            reading={loadingValues ? reading : null}
            page={page}
            pages={pages}
            onPage={setPage}
          />
        </Panel>
      ) : null}

      {result && meta ? (
        <Panel
          title={t("Change the selected listings")}
          info={t("To add new listings use Add by link. Changes here apply to the selected listings and are shown for checking first.")}
          subtitle={tn(selected.size, "Applies to {n} selected listing.", "Applies to {n} selected listings.")}
          footer={
            <div className="flex items-center justify-end">
              <Button
                variant={op.kind === "delete" ? "danger" : "primary"}
                size="md"
                isDisabled={!canPreview || previewing}
                onPress={showPreview}
                startContent={previewing ? <Spinner size={16} /> : null}
              >
                <span className="tabular-nums">
                  {previewing ? (reading ? t("Reading {progress}", { progress: progress(reading) }) : t("Preparing…")) : t("Preview the changes")}
                </span>
              </Button>
            </div>
          }
        >
          <OptionCards
            label={t("What to change")}
            value={op.kind}
            options={kinds}
            onChange={(id) => setOp({ kind: id as BulkKind, price_mode: "percent" })}
          />
          <div className="grid gap-x-5 gap-y-4 sm:grid-cols-2">
            {op.kind === "price" ? (
              <>
                <Choice
                  label={t("How")}
                  value={op.price_mode || "percent"}
                  options={[
                    { id: "percent", label: t("By percent (%)") },
                    { id: "amount", label: t("By amount (€)") },
                    { id: "set", label: t("New price (€)") },
                  ]}
                  onChange={(id) => setOperation({ price_mode: id as BulkOperation["price_mode"] })}
                />
                <NumberInput
                  label={op.price_mode === "set" ? t("New price") : t("Change")}
                  info={op.price_mode === "set" ? undefined : t("Use a minus sign to lower the price, e.g. −5.")}
                  value={op.value ?? NaN}
                  onChange={(v) => setOperation({ value: Number.isFinite(v) ? v : null })}
                />
              </>
            ) : null}
            {op.kind === "status" ? (
              <Choice
                label={t("New status")}
                placeholder={t("Choose…")}
                value={op.status_id ? String(op.status_id) : null}
                options={(meta.statuses ?? []).map((s) => ({ id: String(s.id), label: s.name }))}
                onChange={(id) => setOperation({ status_id: Number(id) })}
              />
            ) : null}
            {op.kind === "owner_agent" || op.kind === "service_agent" ? (
              <Choice
                label={op.kind === "owner_agent" ? t("New responsible agent") : t("New service agent")}
                placeholder={t("Choose…")}
                value={op.agent_id ? String(op.agent_id) : null}
                options={agentOptions}
                onChange={(id) => setOperation({ agent_id: Number(id) })}
              />
            ) : null}
            {op.kind === "street" || op.kind === "contact_name" ? (
              <>
                <TextInput
                  label={t("Find")}
                  info={t("Capitals and accents do not matter.")}
                  value={op.find || ""}
                  onChange={(v) => setOperation({ find: v })}
                />
                <TextInput label={t("Replace with")} value={op.replace || ""} onChange={(v) => setOperation({ replace: v })} />
              </>
            ) : null}
            {op.kind === "contact_name" ? (
              <div className="flex items-center gap-1 sm:col-span-2">
                <Checkbox className="text-sm" isSelected={!!op.office_format} onChange={(on) => setOperation({ office_format: on })}>
                  {t("Write names in capitals without accents")}
                </Checkbox>
                <Badge className="ml-1 font-mono">@ΠΑΠΑΔΟΠΟΥΛΟΣ ΓΙΑΝΝΗΣ</Badge>
              </div>
            ) : null}
            {op.kind === "fields" ? (
              <div className="sm:col-span-2">
                <FieldEditor meta={meta} rows={editRows} onChange={setEditRows} />
              </div>
            ) : null}
            {op.kind === "delete" ? (
              <Callout tone="danger" title={t("Deleted listings cannot be brought back from here.")} className="sm:col-span-2" />
            ) : null}
          </div>
        </Panel>
      ) : null}

      {task ? (
        <Panel
          title={running ? t("Applying the changes…") : t("Last bulk change")}
          subtitle={
            <span className="tabular-nums">
              {t("{done} of {total} done, {failed} failed", { done: task.done, total: task.total, failed: task.failed })}
            </span>
          }
          actions={
            running ? (
              <Spinner size={16} />
            ) : (
              <Badge tone={task.state === "done" && !task.failed ? "success" : task.state === "done" ? "warning" : "danger"}>
                {task.state === "done" ? t("Finished") : task.state === "stopped" ? t("Stopped") : t("Error")}
              </Badge>
            )
          }
        >
          {task.message ? <Callout tone="danger" title={tx(task.message)} /> : null}
          <div className="flex max-h-72 flex-col divide-y divide-line-subtle overflow-auto text-sm">
            {task.results.map((r, i) => (
              <div key={`${r.id}-${i}`} className="flex items-start justify-between gap-3 py-2">
                <div className="min-w-0">
                  <div className="truncate">{r.label}</div>
                  {r.error ? <div className="text-xs text-danger">{tx(r.error)}</div> : null}
                </div>
                <Badge tone={r.status === "done" ? "success" : r.status === "failed" ? "danger" : "neutral"}>
                  {r.status === "done" ? t("Done") : r.status === "failed" ? t("Failed") : r.status === "dry_run" ? t("Dry run") : t("Unchanged")}
                </Badge>
              </div>
            ))}
          </div>
        </Panel>
      ) : null}

      <FullExportDialog
        isOpen={fullExport}
        ids={selected.size === rows.length ? [] : [...selected]}
        count={selected.size}
        onClose={() => setFullExport(false)}
      />
      <PreviewDialog preview={preview} kind={previewKind} applying={applying} onApply={apply} onClose={() => setPreview(null)} />
    </div>
  );
}

type BulkChangeList = Awaited<ReturnType<typeof api.bulkPreview>>["changes"];
