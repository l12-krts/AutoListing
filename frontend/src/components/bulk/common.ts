import { useEffect, useState } from "react";
import { api } from "../../lib/api";
import type { Lang } from "../../lib/i18n";
import type { BulkCell, BulkField, BulkReading, EditAction, FieldKind } from "../../lib/types";

/** Rows per table page. Columns the grid rows lack are read for one page at a time. */
export const PAGE = 50;

export const fieldLabel = (f: { en: string; el: string }, lang: Lang) => (lang === "el" ? f.el : f.en);

/** "Παλαιό Ψυχικό" → "παλαιο ψυχικο": accents and capitals do not matter when searching a list. */
export const fold = (s?: string | null) => (s || "").normalize("NFD").replace(/\p{M}/gu, "").toLowerCase().trim();

export const formatCell = (value: BulkCell | undefined) =>
  typeof value === "number" ? value.toLocaleString("el-GR") : value ?? "";

/** Fields the user can search in a picker: label in either language, group, or key. */
export function matchesField(f: BulkField, query: string, groupName: string): boolean {
  const q = fold(query);
  if (!q) return true;
  return [f.en, f.el, groupName, f.key].some((text) => fold(text).includes(q));
}

/** The actions each kind of field allows (the backend's ``bulk.ACTIONS``). */
export const ACTIONS: Record<FieldKind, EditAction[]> = {
  number: ["set", "add", "percent", "clear"],
  decimal: ["set", "add", "percent", "clear"],
  text: ["set", "replace", "prepend", "append", "clear"],
  longtext: ["set", "replace", "prepend", "append", "clear"],
  bool: ["set"],
  choice: ["set", "clear"],
  date: ["set", "clear"],
};

/** Fields that must keep a value (the backend's ``bulk._REQUIRED``). */
export const REQUIRED = new Set(["f:CurrentPrice", "f:ListingTypeID"]);

export function saveFile(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  window.setTimeout(() => URL.revokeObjectURL(url), 10_000);
}

/**
 * How far the backend's ListingDetailsFull reads are while `active` (a page of values, the export, a
 * preview). Null when nothing is known yet: the counter keeps the last batch's numbers, so only a batch
 * that is still going (done < total) counts as progress.
 */
export function useReading(active: boolean): BulkReading | null {
  const [reading, setReading] = useState<BulkReading | null>(null);
  useEffect(() => {
    if (!active) {
      setReading(null);
      return;
    }
    let alive = true;
    const poll = () =>
      api
        .bulkReading()
        .then((r) => alive && setReading(r.total > 0 && r.done < r.total ? r : null))
        .catch(() => undefined);
    const timer = window.setInterval(poll, 400);
    return () => {
      alive = false;
      window.clearInterval(timer);
    };
  }, [active]);
  return reading;
}
