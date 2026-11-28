import { Button, ChevronDownIcon, cn, Input, inputFrame, Popover, Segment, SegmentedControl } from "krts.ui";
import { Plus, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Button as RACButton, ComboBox, ListBox, ListBoxItem } from "react-aria-components";
import { useT } from "../../lib/i18n";
import type { BulkField, BulkMeta, EditAction, FieldEdit } from "../../lib/types";
import { Choice, NumberInput, TextAreaInput, TextInput } from "../ui";
import { ACTIONS, fieldLabel, matchesField, REQUIRED } from "./common";

/** One change of the field editor: field → action → value. */
export interface EditRow {
  id: string;
  field: string | null;
  action: EditAction;
  value: string | number | boolean | null;
  find: string;
  replace: string;
}

let nextId = 0;
export const newRow = (): EditRow => ({ id: `edit-${++nextId}`, field: null, action: "set", value: null, find: "", replace: "" });

const isNumber = (f: BulkField) => f.kind === "number" || f.kind === "decimal";

/** Whether a row is complete (the backend checks the same in ``bulk._check_operation``). */
export function rowReady(row: EditRow, field: BulkField | undefined): boolean {
  if (!field || !row.field) return false;
  if (!ACTIONS[field.kind].includes(row.action)) return false;
  if (row.action === "clear") return !REQUIRED.has(field.key);
  if (row.action === "replace") return row.find.trim() !== "";
  if (field.kind === "bool") return true;
  if (isNumber(field)) {
    if (typeof row.value !== "number" || !Number.isFinite(row.value)) return false;
    return row.action !== "percent" || (row.value >= -90 && row.value <= 300);
  }
  if (field.kind === "date") return typeof row.value === "string" && /^\d{4}-\d\d-\d\d$/.test(row.value);
  return row.value != null && String(row.value).trim() !== "";
}

/** The rows as the backend's ``FieldEdit`` list. */
export function toEdits(rows: EditRow[]): FieldEdit[] {
  return rows
    .filter((r) => r.field)
    .map((r) => ({ field: r.field as string, action: r.action, value: r.value, find: r.find, replace: r.replace }));
}

function FieldSelect({
  fields,
  meta,
  value,
  onChange,
}: {
  fields: BulkField[];
  meta: BulkMeta;
  value: string | null;
  onChange: (key: string) => void;
}) {
  const { t, lang } = useT();
  const [query, setQuery] = useState("");
  const groupName = (f: BulkField) => (meta.groups[f.group] ? fieldLabel(meta.groups[f.group], lang) : "");
  // Matched in both languages and without accents ("θερμανση" or "heating" finds Θέρμανση). The text of the
  // chosen field is not a search: reopening the list then shows every field.
  const chosen = fields.find((f) => f.key === value);
  const q = chosen && query === fieldLabel(chosen, lang) ? "" : query;
  const items = useMemo(
    () => {
      const found = fields.filter((f) => matchesField(f, q, groupName(f)));
      // The chosen field stays in the list, or the box would lose its text when left mid-search.
      return chosen && !found.includes(chosen) ? [...found, chosen] : found;
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [fields, q, lang, chosen],
  );
  return (
    <ComboBox
      aria-label={t("Field")}
      items={items}
      selectedKey={value}
      onSelectionChange={(key) => key != null && onChange(String(key))}
      onInputChange={setQuery}
      menuTrigger="focus"
      className="group flex min-w-0 flex-col"
    >
      <div className={cn(inputFrame, "h-9 text-sm")}>
        <Input placeholder={t("Choose a field…")} className="px-3" />
        <RACButton className="mr-1 grid size-7 shrink-0 place-items-center rounded-md text-fg-subtle outline-none transition-colors duration-150 hover:bg-surface-hover hover:text-fg">
          <ChevronDownIcon size={15} className="transition-transform duration-200 ease-out group-open:rotate-180" />
        </RACButton>
      </div>
      <Popover placement="bottom start" className="min-w-(--trigger-width)">
        <ListBox
          className="max-h-80 overflow-auto p-1.5 outline-none"
          renderEmptyState={() => <div className="px-2.5 py-2 text-sm text-fg-muted">{t("No matching field")}</div>}
        >
          {(f: BulkField) => (
            <ListBoxItem
              id={f.key}
              textValue={fieldLabel(f, lang)}
              className="flex cursor-default items-center justify-between gap-3 rounded-control px-2.5 py-1.5 text-sm text-fg outline-none select-none focus:bg-surface-hover pressed:bg-surface-pressed selected:font-medium"
            >
              <span className="truncate">{fieldLabel(f, lang)}</span>
              <span className="shrink-0 text-xs text-fg-subtle">{groupName(f)}</span>
            </ListBoxItem>
          )}
        </ListBox>
      </Popover>
    </ComboBox>
  );
}

function ValueInput({ row, field, onChange }: { row: EditRow; field: BulkField; onChange: (patch: Partial<EditRow>) => void }) {
  const { t } = useT();
  if (row.action === "clear") {
    return <p className="flex h-9 items-center text-sm text-fg-muted">{t("The field is emptied.")}</p>;
  }
  if (row.action === "replace") {
    return (
      <div className="grid grid-cols-2 gap-2">
        <TextInput aria-label={t("Find")} placeholder={t("Find")} value={row.find} onChange={(find) => onChange({ find })} />
        <TextInput aria-label={t("Replace with")} placeholder={t("Replace with")} value={row.replace} onChange={(replace) => onChange({ replace })} />
      </div>
    );
  }
  if (field.kind === "bool") {
    return (
      <SegmentedControl
        aria-label={t("Value")}
        selectedKeys={[row.value === false ? "no" : "yes"]}
        onSelectionChange={(keys) => onChange({ value: [...keys][0] !== "no" })}
      >
        <Segment id="yes">{t("Yes")}</Segment>
        <Segment id="no">{t("No")}</Segment>
      </SegmentedControl>
    );
  }
  if (isNumber(field)) {
    const placeholder = row.action === "percent" ? t("% (− for less)") : row.action === "add" ? t("Amount (− for less)") : t("New value");
    return (
      <NumberInput
        aria-label={t("Value")}
        placeholder={placeholder}
        value={typeof row.value === "number" ? row.value : NaN}
        onChange={(v) => onChange({ value: Number.isFinite(v) ? v : null })}
        formatOptions={field.kind === "decimal" || row.action === "percent" ? { maximumFractionDigits: 4 } : { maximumFractionDigits: 0 }}
      />
    );
  }
  if (field.kind === "choice" && field.options?.length) {
    return (
      <Choice
        aria-label={t("Value")}
        placeholder={t("Choose…")}
        value={row.value == null ? null : String(row.value)}
        options={field.options.map((o) => ({ id: o.value, label: o.label }))}
        onChange={(value) => onChange({ value })}
      />
    );
  }
  if (field.kind === "date") {
    return <TextInput aria-label={t("Value")} type="date" value={String(row.value ?? "")} onChange={(value) => onChange({ value: value || null })} />;
  }
  const placeholder = row.action === "prepend" ? t("Text to add before") : row.action === "append" ? t("Text to add after") : t("New value");
  if (field.kind === "longtext") {
    return (
      <TextAreaInput
        aria-label={t("Value")}
        placeholder={placeholder}
        rows={2}
        value={String(row.value ?? "")}
        onChange={(value) => onChange({ value })}
      />
    );
  }
  return <TextInput aria-label={t("Value")} placeholder={placeholder} value={String(row.value ?? "")} onChange={(value) => onChange({ value })} />;
}

interface Props {
  meta: BulkMeta;
  rows: EditRow[];
  onChange: (rows: EditRow[]) => void;
}

/** Change any editable fields of the selected listings at once: one row per field. */
export function FieldEditor({ meta, rows, onChange }: Props) {
  const { t } = useT();
  const editable = useMemo(() => meta.fields.filter((f) => f.editable && f.key.includes(":")), [meta.fields]);
  const byKey = useMemo(() => new Map(editable.map((f) => [f.key, f])), [editable]);

  const actionLabels: Record<EditAction, string> = {
    set: t("Set to"),
    add: t("Add"),
    percent: t("Change by %"),
    clear: t("Empty it"),
    replace: t("Find & replace"),
    prepend: t("Add before"),
    append: t("Add after"),
  };

  const update = (id: string, patch: Partial<EditRow>) => onChange(rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));

  const pickField = (row: EditRow, key: string) => {
    const field = byKey.get(key);
    if (!field || key === row.field) return;
    // A new field starts over: its first action, and a value that fits it.
    update(row.id, { field: key, action: ACTIONS[field.kind][0], value: field.kind === "bool" ? true : null, find: "", replace: "" });
  };

  return (
    <div className="flex flex-col gap-2">
      <div className="hidden grid-cols-[minmax(0,1.3fr)_minmax(0,0.9fr)_minmax(0,1.6fr)_2.25rem] gap-2 px-0.5 text-[13px] font-medium text-fg-muted sm:grid">
        <span>{t("Field")}</span>
        <span>{t("Change")}</span>
        <span>{t("Value")}</span>
        <span />
      </div>
      {rows.map((row) => {
        const field = row.field ? byKey.get(row.field) : undefined;
        const used = new Set(rows.filter((r) => r.id !== row.id && r.field).map((r) => r.field as string));
        const choices = editable.filter((f) => !used.has(f.key));
        const actions = field ? ACTIONS[field.kind].filter((a) => a !== "clear" || !REQUIRED.has(field.key)) : [];
        return (
          <div
            key={row.id}
            className={cn(
              "grid items-start gap-2 rounded-[10px] border border-line-subtle bg-surface/40 p-2 sm:grid-cols-[minmax(0,1.3fr)_minmax(0,0.9fr)_minmax(0,1.6fr)_2.25rem] sm:border-0 sm:bg-transparent sm:p-0",
              "transition-[opacity,translate] duration-200 ease-out starting:-translate-y-1 starting:opacity-0 motion-reduce:starting:translate-y-0",
            )}
          >
            <FieldSelect fields={choices} meta={meta} value={row.field} onChange={(key) => pickField(row, key)} />
            {field ? (
              <Choice
                aria-label={t("Change")}
                value={row.action}
                options={actions.map((a) => ({ id: a, label: actionLabels[a] }))}
                onChange={(action) => update(row.id, { action: action as EditAction })}
                isDisabled={actions.length < 2}
              />
            ) : (
              <div className="hidden h-9 sm:block" />
            )}
            {field ? <ValueInput row={row} field={field} onChange={(patch) => update(row.id, patch)} /> : <div className="hidden h-9 sm:block" />}
            <Button
              isIconOnly
              size="sm"
              variant="ghost"
              aria-label={t("Remove this change")}
              onPress={() => onChange(rows.length > 1 ? rows.filter((r) => r.id !== row.id) : [newRow()])}
              className="justify-self-end"
            >
              <X className="size-4" />
            </Button>
          </div>
        );
      })}
      <div>
        <Button size="sm" variant="ghost" onPress={() => onChange([...rows, newRow()])} startContent={<Plus className="size-4" />}>
          {t("Add a change")}
        </Button>
      </div>
    </div>
  );
}
