import {
  Alert,
  Button,
  Card,
  Checkbox,
  Chip,
  Description,
  Disclosure,
  Input,
  Label,
  Modal,
  NumberField,
  Separator,
  Spinner,
  Table,
  TextField,
} from "@heroui/react";
import { ArrowLeft, ChevronLeft, ChevronRight, Eye, FileSpreadsheet, Search, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { useEffect, useMemo, useState } from "react";
import { api } from "../lib/api";
import { useT } from "../lib/i18n";
import type { BulkChange, BulkFilters, BulkKind, BulkMeta, BulkOperation, BulkRow, BulkSearchResult, BulkTask } from "../lib/types";
import { AreaPicker } from "./AreaPicker";
import { useApp } from "./AppContext";
import { Choice } from "./Choice";
import { RangeField } from "./RangeField";

const ANY = "any";
const PAGE = 50;
const COLUMNS_KEY = "autolisting.bulkColumns";

const EMPTY_FILTERS: BulkFilters = { statuses: [], areas: [], limit: 1000 };

function loadColumns(fallback: string[]): string[] {
  try {
    const saved = JSON.parse(localStorage.getItem(COLUMNS_KEY) || "null");
    if (Array.isArray(saved) && saved.length) return saved;
  } catch {
    /* ignore */
  }
  return fallback;
}

function saveFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

const formatCell = (value: string | number | null | undefined) =>
  typeof value === "number" ? value.toLocaleString("el-GR") : value ?? "";

interface Props {
  onBack: () => void;
}

/** Find CRM listings with filters, download them as .xlsx and change many of them at once (preview + confirm). */
export function BulkEditor({ onBack }: Props) {
  const { showError } = useApp();
  const { t, tx, tn, lang } = useT();
  const [meta, setMeta] = useState<BulkMeta | null>(null);
  const [filters, setFilters] = useState<BulkFilters>(EMPTY_FILTERS);
  const [searching, setSearching] = useState(false);
  const [result, setResult] = useState<BulkSearchResult | null>(null);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [page, setPage] = useState(0);
  const [columns, setColumns] = useState<string[]>([]);
  const [exporting, setExporting] = useState(false);
  const [op, setOp] = useState<BulkOperation>({ kind: "price", price_mode: "percent" });
  const [previewing, setPreviewing] = useState(false);
  const [preview, setPreview] = useState<{ token: string; changes: BulkChange[] } | null>(null);
  const [checked, setChecked] = useState(false);
  const [applying, setApplying] = useState(false);
  const [task, setTask] = useState<BulkTask | null>(null);

  useEffect(() => {
    api
      .bulkMeta()
      .then((m) => {
        setMeta(m);
        setColumns(loadColumns(m.default_columns));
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

  const set = (patch: Partial<BulkFilters>) => setFilters((f) => ({ ...f, ...patch }));
  const setOperation = (patch: Partial<BulkOperation>) => setOp((o) => ({ ...o, ...patch }));

  const search = async () => {
    setSearching(true);
    try {
      const res = await api.bulkSearch(filters);
      setResult(res);
      setSelected(new Set(res.rows.map((r) => r._id)));
      setPage(0);
    } catch (err) {
      showError(err);
    } finally {
      setSearching(false);
    }
  };

  const rows = result?.rows ?? [];
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const visible = rows.slice(page * PAGE, page * PAGE + PAGE);
  const columnLabel = useMemo(() => {
    const map: Record<string, string> = {};
    for (const c of meta?.columns ?? []) map[c.key] = lang === "el" ? c.el : c.en;
    return map;
  }, [meta, lang]);

  const toggle = (row: BulkRow, on: boolean) => {
    const next = new Set(selected);
    if (on) next.add(row._id);
    else next.delete(row._id);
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

  const showPreview = async () => {
    setPreviewing(true);
    try {
      const res = await api.bulkPreview([...selected], op);
      setChecked(false);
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

  const agentOptions = [{ id: ANY, label: t("Choose…") }, ...(meta?.agents ?? []).map((a) => ({ id: String(a.id), label: a.name }))];
  const kinds: { id: BulkKind; label: string }[] = [
    { id: "price", label: t("Change the price") },
    { id: "status", label: t("Change the status") },
    { id: "owner_agent", label: t("Change the responsible agent") },
    { id: "service_agent", label: t("Change the service agent") },
    { id: "street", label: t("Fix street names (find & replace)") },
    { id: "contact_name", label: t("Fix owner contact names") },
    { id: "delete", label: t("Delete the listings") },
  ];
  const running = task?.state === "running";
  const canPreview = selected.size > 0 && !running;

  return (
    <motion.div initial={{ opacity: 0, y: 16 }} animate={{ opacity: 1, y: 0 }} transition={{ duration: 0.35 }} className="mx-auto flex max-w-6xl flex-col gap-6">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h1 className="text-xl font-semibold">{t("Bulk changes & lists")}</h1>
          <p className="text-sm text-muted">
            {t("Find listings in your CRM, download them as an Excel file, or change many of them at once. Every change is shown before it is made.")}
          </p>
        </div>
        <Button variant="ghost" onPress={onBack}>
          <ArrowLeft className="size-4" />
          {t("Back")}
        </Button>
      </div>

      {meta?.dry_run ? (
        <Alert status="warning">
          <Alert.Indicator />
          <Alert.Content>
            <Alert.Title>{t("Dry run is on")}</Alert.Title>
            <Alert.Description>{t("Changes are only recorded, nothing is sent to the CRM.")}</Alert.Description>
          </Alert.Content>
        </Alert>
      ) : null}

      <Card>
        <Card.Header>
          <Card.Title>{t("Find listings")}</Card.Title>
        </Card.Header>
        <Card.Content className="grid gap-5 sm:grid-cols-2">
          <div className="sm:col-span-2">
            <AreaPicker value={filters.areas} onChange={(areas) => set({ areas })} />
          </div>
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
          <Choice
            label={t("Responsible agent")}
            value={filters.agent_id ? String(filters.agent_id) : ANY}
            options={[{ id: ANY, label: t("Any") }, ...agentOptions.slice(1)]}
            onChange={(id) => set({ agent_id: id === ANY ? null : Number(id) })}
          />
          <RangeField label={t("Price (€)")} min={filters.price_min} max={filters.price_max} step={1000}
            onChange={(price_min, price_max) => set({ price_min, price_max })} />
          <RangeField label={t("Size (m²)")} min={filters.size_min} max={filters.size_max}
            onChange={(size_min, size_max) => set({ size_min, size_max })} />
          <div className="grid grid-cols-2 gap-2">
            <TextField value={filters.created_from || ""} onChange={(v) => set({ created_from: v || null })}>
              <Label>{t("Created from")}</Label>
              <Input type="date" variant="secondary" />
            </TextField>
            <TextField value={filters.created_to || ""} onChange={(v) => set({ created_to: v || null })}>
              <Label>{t("Created to")}</Label>
              <Input type="date" variant="secondary" />
            </TextField>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <TextField value={filters.address || ""} onChange={(v) => set({ address: v || null })}>
              <Label>{t("Address contains")}</Label>
              <Input variant="secondary" placeholder={t("e.g. Ανοίξεως")} />
            </TextField>
            <TextField value={filters.owner || ""} onChange={(v) => set({ owner: v || null })}>
              <Label>{t("Owner name or phone")}</Label>
              <Input variant="secondary" placeholder={t("e.g. Παπαδόπουλος or 69…")} />
            </TextField>
          </div>
          <Disclosure className="sm:col-span-2">
            <Disclosure.Heading>
              <Button slot="trigger" variant="ghost" size="sm">
                {filters.statuses.length ? t("Status ({n} chosen)", { n: filters.statuses.length }) : t("Status: any")}
                <Disclosure.Indicator />
              </Button>
            </Disclosure.Heading>
            <Disclosure.Content>
              <Disclosure.Body className="grid gap-2 pt-3 sm:grid-cols-3">
                {(meta?.statuses ?? []).map((s) => (
                  <Checkbox
                    key={s.id}
                    isSelected={filters.statuses.includes(s.id)}
                    onChange={(on) => set({ statuses: on ? [...filters.statuses, s.id] : filters.statuses.filter((x) => x !== s.id) })}
                  >
                    <Checkbox.Content>
                      <Checkbox.Control>
                        <Checkbox.Indicator />
                      </Checkbox.Control>
                      {s.name}
                    </Checkbox.Content>
                  </Checkbox>
                ))}
              </Disclosure.Body>
            </Disclosure.Content>
          </Disclosure>
        </Card.Content>
        <Card.Footer className="flex flex-wrap items-end justify-between gap-3">
          <NumberField value={filters.limit} minValue={100} maxValue={10000} step={100}
            onChange={(v) => set({ limit: Number.isFinite(v) ? v : 1000 })}>
            <Label>{t("At most")}</Label>
            <NumberField.Group>
              <NumberField.DecrementButton />
              <NumberField.Input />
              <NumberField.IncrementButton />
            </NumberField.Group>
          </NumberField>
          <Button isPending={searching} onPress={search}>
            <Search className="size-4" />
            {t("Search the CRM")}
          </Button>
        </Card.Footer>
      </Card>

      {result ? (
        <Card>
          <Card.Header className="flex flex-row flex-wrap items-center justify-between gap-3">
            <div>
              <Card.Title>{tn(rows.length, "{n} listing", "{n} listings")}</Card.Title>
              <Card.Description>
                {result.truncated
                  ? t("Showing the first {n} of {total}. Narrow the filters or raise the limit to see the rest.", { n: rows.length, total: result.total })
                  : t("{n} selected", { n: selected.size })}
              </Card.Description>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <Button size="sm" variant="ghost" onPress={() => setSelected(new Set(rows.map((r) => r._id)))}>
                {t("Select all")}
              </Button>
              <Button size="sm" variant="ghost" onPress={() => setSelected(new Set())}>
                {t("Select none")}
              </Button>
              <Button size="sm" variant="secondary" isDisabled={!selected.size} isPending={exporting} onPress={exportXlsx}>
                <FileSpreadsheet className="size-4" />
                {t("Download .xlsx")}
              </Button>
            </div>
          </Card.Header>
          <Card.Content className="flex flex-col gap-3">
            <Disclosure>
              <Disclosure.Heading>
                <Button slot="trigger" variant="ghost" size="sm">
                  {t("Columns ({n})", { n: columns.length })}
                  <Disclosure.Indicator />
                </Button>
              </Disclosure.Heading>
              <Disclosure.Content>
                <Disclosure.Body className="grid gap-2 pt-2 sm:grid-cols-4">
                  {(meta?.columns ?? []).map((c) => (
                    <Checkbox
                      key={c.key}
                      isSelected={columns.includes(c.key)}
                      onChange={(on) =>
                        setColumns(on ? (meta?.columns ?? []).map((x) => x.key).filter((k) => k === c.key || columns.includes(k)) : columns.filter((k) => k !== c.key))
                      }
                    >
                      <Checkbox.Content>
                        <Checkbox.Control>
                          <Checkbox.Indicator />
                        </Checkbox.Control>
                        {lang === "el" ? c.el : c.en}
                      </Checkbox.Content>
                    </Checkbox>
                  ))}
                </Disclosure.Body>
              </Disclosure.Content>
            </Disclosure>
            {/* Keyed by the columns: react-aria caches rendered rows, so changing columns without a rebuild
                gave rows with the old cell count ("Cell count must match column count") and a blank page. */}
            <Table key={columns.join("|")}>
              <Table.ScrollContainer>
                <Table.Content aria-label={t("CRM listings")}>
                  <Table.Header>
                    <Table.Column isRowHeader id="pick">
                      {""}
                    </Table.Column>
                    {columns.map((c) => (
                      <Table.Column key={c} id={c}>
                        {columnLabel[c] || c}
                      </Table.Column>
                    ))}
                  </Table.Header>
                  <Table.Body items={visible} renderEmptyState={() => <span className="text-sm text-muted">{t("No listings match.")}</span>}>
                    {(row) => (
                      <Table.Row id={row._id}>
                        <Table.Cell>
                          <Checkbox aria-label={t("Select listing {code}", { code: String(row.code ?? "") })} isSelected={selected.has(row._id)} onChange={(on) => toggle(row, on)}>
                            <Checkbox.Content>
                              <Checkbox.Control>
                                <Checkbox.Indicator />
                              </Checkbox.Control>
                            </Checkbox.Content>
                          </Checkbox>
                        </Table.Cell>
                        {columns.map((c) => (
                          <Table.Cell key={c}>{formatCell(row[c])}</Table.Cell>
                        ))}
                      </Table.Row>
                    )}
                  </Table.Body>
                </Table.Content>
              </Table.ScrollContainer>
            </Table>
            {pages > 1 ? (
              <div className="flex items-center justify-end gap-2 text-sm">
                <Button isIconOnly size="sm" variant="ghost" aria-label={t("Previous page")} isDisabled={page === 0} onPress={() => setPage(page - 1)}>
                  <ChevronLeft className="size-4" />
                </Button>
                {t("Page {n} of {total}", { n: page + 1, total: pages })}
                <Button isIconOnly size="sm" variant="ghost" aria-label={t("Next page")} isDisabled={page >= pages - 1} onPress={() => setPage(page + 1)}>
                  <ChevronRight className="size-4" />
                </Button>
              </div>
            ) : null}
          </Card.Content>
        </Card>
      ) : null}

      {result ? (
        <Card>
          <Card.Header>
            <Card.Title>{t("Change the selected listings")}</Card.Title>
            <Card.Description>
              {t("To add new listings use Manual upload. Changes here apply to the {n} selected listings and are shown for checking first.", { n: selected.size })}
            </Card.Description>
          </Card.Header>
          <Card.Content className="grid gap-5 sm:grid-cols-2">
            <Choice label={t("What to change")} value={op.kind} options={kinds} onChange={(id) => setOp({ kind: id as BulkKind, price_mode: "percent" })} />
            {op.kind === "price" ? (
              <div className="grid grid-cols-2 gap-2">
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
                <NumberField value={op.value ?? NaN} onChange={(v) => setOperation({ value: Number.isFinite(v) ? v : null })}>
                  <Label>{op.price_mode === "set" ? t("New price") : t("Change (− for less)")}</Label>
                  <NumberField.Group>
                    <NumberField.Input />
                  </NumberField.Group>
                </NumberField>
              </div>
            ) : null}
            {op.kind === "status" ? (
              <Choice
                label={t("New status")}
                value={op.status_id ? String(op.status_id) : ANY}
                options={[{ id: ANY, label: t("Choose…") }, ...(meta?.statuses ?? []).map((s) => ({ id: String(s.id), label: s.name }))]}
                onChange={(id) => setOperation({ status_id: id === ANY ? null : Number(id) })}
              />
            ) : null}
            {op.kind === "owner_agent" || op.kind === "service_agent" ? (
              <Choice
                label={op.kind === "owner_agent" ? t("New responsible agent") : t("New service agent")}
                value={op.agent_id ? String(op.agent_id) : ANY}
                options={agentOptions}
                onChange={(id) => setOperation({ agent_id: id === ANY ? null : Number(id) })}
              />
            ) : null}
            {op.kind === "street" || op.kind === "contact_name" ? (
              <div className="grid grid-cols-2 gap-2">
                <TextField value={op.find || ""} onChange={(v) => setOperation({ find: v })}>
                  <Label>{t("Find")}</Label>
                  <Input variant="secondary" />
                </TextField>
                <TextField value={op.replace || ""} onChange={(v) => setOperation({ replace: v })}>
                  <Label>{t("Replace with")}</Label>
                  <Input variant="secondary" />
                </TextField>
              </div>
            ) : null}
            {op.kind === "contact_name" ? (
              <Checkbox isSelected={!!op.office_format} onChange={(on) => setOperation({ office_format: on })}>
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                  {t("Write names in capitals without accents")}
                </Checkbox.Content>
                <Description>{t("The office's format, e.g. @ΠΑΠΑΔΟΠΟΥΛΟΣ ΓΙΑΝΝΗΣ.")}</Description>
              </Checkbox>
            ) : null}
            {op.kind === "delete" ? (
              <Alert status="danger" className="sm:col-span-2">
                <Alert.Indicator />
                <Alert.Content>
                  <Alert.Title>{t("Deleted listings cannot be brought back from here.")}</Alert.Title>
                </Alert.Content>
              </Alert>
            ) : null}
          </Card.Content>
          <Card.Footer>
            <Button isDisabled={!canPreview} isPending={previewing} onPress={showPreview}>
              <Eye className="size-4" />
              {t("Preview the changes")}
            </Button>
          </Card.Footer>
        </Card>
      ) : null}

      {task ? (
        <Card>
          <Card.Header className="flex flex-row items-center justify-between gap-3">
            <div>
              <Card.Title>{running ? t("Applying the changes…") : t("Last bulk change")}</Card.Title>
              <Card.Description>
                {t("{done} of {total} done, {failed} failed", { done: task.done, total: task.total, failed: task.failed })}
              </Card.Description>
            </div>
            {running ? <Spinner size="sm" /> : (
              <Chip size="sm" variant="soft" color={task.state === "done" && !task.failed ? "success" : task.state === "done" ? "warning" : "danger"}>
                {task.state === "done" ? t("Finished") : task.state === "stopped" ? t("Stopped") : t("Error")}
              </Chip>
            )}
          </Card.Header>
          <Card.Content className="flex flex-col gap-2">
            {task.message ? (
              <Alert status="danger">
                <Alert.Indicator />
                <Alert.Content>
                  <Alert.Title>{tx(task.message)}</Alert.Title>
                </Alert.Content>
              </Alert>
            ) : null}
            <div className="flex max-h-72 flex-col divide-y divide-separator overflow-auto text-sm">
              {task.results.map((r, i) => (
                <div key={`${r.id}-${i}`} className="flex items-start justify-between gap-3 py-1.5">
                  <div className="min-w-0">
                    <div className="truncate">{r.label}</div>
                    {r.error ? <div className="text-xs text-danger">{tx(r.error)}</div> : null}
                  </div>
                  <Chip size="sm" variant="soft" color={r.status === "done" ? "success" : r.status === "failed" ? "danger" : "default"}>
                    {r.status === "done" ? t("Done") : r.status === "failed" ? t("Failed") : r.status === "dry_run" ? t("Dry run") : t("Unchanged")}
                  </Chip>
                </div>
              ))}
            </div>
          </Card.Content>
        </Card>
      ) : null}

      <Modal.Backdrop isOpen={!!preview} onOpenChange={(open) => !open && setPreview(null)}>
        <Modal.Container size="lg" scroll="inside">
          <Modal.Dialog>
            <Modal.Header>
              <Modal.Icon className={op.kind === "delete" ? "bg-danger-soft text-danger" : "bg-warning-soft text-warning"}>
                <TriangleAlert className="size-5" />
              </Modal.Icon>
              <Modal.Heading>{tn(preview?.changes.length ?? 0, "{n} change", "{n} changes")}</Modal.Heading>
            </Modal.Header>
            <Modal.Body className="flex flex-col gap-3">
              {preview && preview.changes.length === 0 ? <p>{t("Nothing would change on the selected listings.")}</p> : null}
              <div className="flex flex-col divide-y divide-separator text-sm">
                {preview?.changes.slice(0, 500).map((c) => (
                  <div key={`${c.target}-${c.id}`} className="flex flex-col gap-0.5 py-1.5">
                    <span className="font-medium">{c.label}</span>
                    <span className="text-muted">
                      {op.kind === "delete" ? t("will be deleted") : `${c.before || "—"} → ${c.after || "—"}`}
                    </span>
                  </div>
                ))}
              </div>
              {preview && preview.changes.length > 500 ? (
                <p className="text-sm text-muted">{t("…and {n} more.", { n: preview.changes.length - 500 })}</p>
              ) : null}
              <Separator />
              {preview?.changes.length ? (
                <Checkbox isSelected={checked} onChange={setChecked}>
                  <Checkbox.Content>
                    <Checkbox.Control>
                      <Checkbox.Indicator />
                    </Checkbox.Control>
                    {t("I checked these changes. They are made in the live CRM.")}
                  </Checkbox.Content>
                </Checkbox>
              ) : null}
            </Modal.Body>
            <Modal.Footer>
              <Button slot="close" variant="secondary">
                {t("Cancel")}
              </Button>
              <Button
                variant={op.kind === "delete" ? "danger" : "primary"}
                isDisabled={!checked || !preview?.changes.length}
                isPending={applying}
                onPress={apply}
              >
                {tn(preview?.changes.length ?? 0, "Apply {n} change", "Apply {n} changes")}
              </Button>
            </Modal.Footer>
          </Modal.Dialog>
        </Modal.Container>
      </Modal.Backdrop>
    </motion.div>
  );
}
