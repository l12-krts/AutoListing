import { Button } from "krts.ui";
import { Clock } from "lucide-react";
import { useMemo, useState } from "react";
import { useT } from "../../lib/i18n";
import type { BulkField, BulkMeta } from "../../lib/types";
import { ChipList, ComboField } from "../ui";
import { fieldLabel, matchesField } from "./common";

interface Props {
  meta: BulkMeta;
  value: string[];
  onChange: (columns: string[]) => void;
}

/** Choose the table's / file's columns like the areas: type to find a field, pick it, remove its chip. */
export function ColumnPicker({ meta, value, onChange }: Props) {
  const { t, lang } = useT();
  const [input, setInput] = useState("");
  // The whole list only when the chevron opened it; otherwise only what matches the typed text, so the
  // list closes after a pick instead of popping up again over the table.
  const [showAll, setShowAll] = useState(false);
  const byKey = useMemo(() => new Map(meta.fields.map((f) => [f.key, f])), [meta.fields]);
  const groupName = (f: BulkField) => (meta.groups[f.group] ? fieldLabel(meta.groups[f.group], lang) : f.group);

  const items = useMemo(
    () =>
      showAll || input.trim()
        ? meta.fields.filter((f) => f.column && !value.includes(f.key) && matchesField(f, input, groupName(f))).slice(0, 80)
        : [],
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [meta.fields, value, input, lang, showAll],
  );
  const chosen = value.map((key) => byKey.get(key)).filter((f): f is BulkField => !!f);
  const isDefault = value.join("|") === meta.default_columns.join("|");

  return (
    <div className="flex flex-col gap-2.5">
      <ComboField
        label={t("Columns")}
        info={t("The columns of the table and of the Excel file, in this order. Fields marked with a clock are read listing by listing, so they load page by page and make the download slower.")}
        placeholder={t("Add a column, e.g. Υ/Δ, Θέρμανση, Περιγραφή…")}
        items={items}
        itemKey={(f) => f.key}
        itemText={(f) => fieldLabel(f, lang)}
        renderItem={(f) => (
          <span className="flex min-w-0 flex-1 items-center justify-between gap-3">
            <span className="truncate">{fieldLabel(f, lang)}</span>
            <span className="flex shrink-0 items-center gap-1 text-xs text-fg-subtle">
              {groupName(f)}
              {f.in_row ? null : <Clock className="size-3" aria-label={t("Read per listing")} />}
            </span>
          </span>
        )}
        inputValue={input}
        onInputChange={setInput}
        onPick={(key) => {
          onChange([...value, key]);
          setInput("");
        }}
        onOpenChange={(open, trigger) => setShowAll(open && trigger === "manual")}
        emptyText={t("No matching field")}
      />
      <div className="flex flex-wrap items-start gap-2">
        <ChipList
          aria-label={t("Chosen columns")}
          items={chosen}
          itemKey={(f) => f.key}
          itemText={(f) => fieldLabel(f, lang)}
          renderItem={(f) => (
            <>
              <span className="truncate">{fieldLabel(f, lang)}</span>
              {f.in_row ? null : <Clock className="size-3 shrink-0 text-fg-subtle" aria-hidden />}
            </>
          )}
          onRemove={(keys) => onChange(value.filter((k) => !keys.has(k)))}
          className="min-w-0 flex-1"
        />
        {isDefault ? null : (
          <Button size="xs" variant="ghost" onPress={() => onChange(meta.default_columns)}>
            {t("Reset")}
          </Button>
        )}
      </div>
    </div>
  );
}
