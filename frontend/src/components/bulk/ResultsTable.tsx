import { Button, Checkbox, cn, ProgressBar, Skeleton } from "krts.ui";
import { ChevronLeft, ChevronRight, ExternalLink } from "lucide-react";
import { openExternal } from "../../lib/format";
import { useT } from "../../lib/i18n";
import type { BulkCell, BulkReading, BulkRow } from "../../lib/types";
import { formatCell } from "./common";

interface Props {
  columns: string[];
  labels: Record<string, string>;
  rows: BulkRow[];
  /** A cell's value, or undefined while it is still being read. */
  cell: (row: BulkRow, column: string) => BulkCell | undefined;
  selected: Set<number>;
  onToggle: (id: number, on: boolean) => void;
  onTogglePage: (on: boolean) => void;
  loading: boolean;
  reading: BulkReading | null;
  page: number;
  pages: number;
  onPage: (page: number) => void;
}

const NUMERIC = new Set(["price", "size", "price_sqm", "f:CurrentPrice", "f:Size"]);

/** The search results, one page at a time; columns the grid rows lack are filled in as they are read. */
export function ResultsTable({ columns, labels, rows, cell, selected, onToggle, onTogglePage, loading, reading, page, pages, onPage }: Props) {
  const { t } = useT();
  const pageSelected = rows.filter((r) => selected.has(r._id)).length;
  const all = rows.length > 0 && pageSelected === rows.length;

  return (
    <div className="flex flex-col gap-2">
      <div className="relative overflow-hidden rounded-[12px] border border-line-subtle">
        {/* Reading progress for this page, as a hairline on top of the table. */}
        <div
          aria-hidden
          className={cn(
            "absolute inset-x-0 top-0 z-20 h-0.5 overflow-hidden transition-opacity duration-200 ease-out",
            loading ? "opacity-100" : "opacity-0",
          )}
        >
          {reading ? (
            <div
              className="h-full origin-left bg-primary transition-transform duration-300 ease-linear"
              style={{ transform: `scaleX(${reading.done / reading.total})` }}
            />
          ) : (
            <div className="h-full w-full origin-left animate-krts-indeterminate bg-primary" />
          )}
        </div>
        <div className="max-h-[62vh] overflow-auto">
          <table className="w-full border-separate border-spacing-0 text-sm">
            <thead className="sticky top-0 z-10 bg-overlay">
              <tr>
                <th className="w-11 border-b border-line-subtle px-3 py-2 text-left">
                  <Checkbox
                    aria-label={t("Select this page")}
                    isSelected={all}
                    isIndeterminate={pageSelected > 0 && !all}
                    onChange={onTogglePage}
                  />
                </th>
                {columns.map((c) => (
                  <th
                    key={c}
                    scope="col"
                    className={cn(
                      "border-b border-line-subtle px-3 py-2.5 text-[13px] font-medium whitespace-nowrap text-fg-muted",
                      NUMERIC.has(c) ? "text-right" : "text-left",
                    )}
                  >
                    {labels[c] || c}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan={columns.length + 1} className="px-3 py-10 text-center text-fg-muted">
                    {t("No listings match.")}
                  </td>
                </tr>
              ) : null}
              {rows.map((row) => {
                const isSelected = selected.has(row._id);
                return (
                  <tr key={row._id} className={cn("transition-colors duration-100", isSelected ? "bg-surface/50" : "hover:bg-surface/40")}>
                    <td className="border-b border-line-subtle px-3 py-1.5">
                      <Checkbox
                        aria-label={t("Select listing {code}", { code: String(row.code ?? row._id) })}
                        isSelected={isSelected}
                        onChange={(on) => onToggle(row._id, on)}
                      />
                    </td>
                    {columns.map((c) => {
                      const value = cell(row, c);
                      const text = formatCell(value);
                      return (
                        <td
                          key={c}
                          title={typeof text === "string" && text.length > 40 ? text : undefined}
                          className={cn(
                            "max-w-[18rem] truncate border-b border-line-subtle px-3 py-2",
                            NUMERIC.has(c) || typeof value === "number" ? "text-right tabular-nums" : "",
                          )}
                        >
                          {value === undefined ? (
                            loading ? (
                              <Skeleton className="inline-block h-3.5 w-16 align-middle" />
                            ) : (
                              <span className="text-fg-subtle">—</span>
                            )
                          ) : c === "link" && typeof value === "string" && value.startsWith("http") ? (
                            <button
                              type="button"
                              onClick={() => openExternal(value)}
                              className="inline-flex items-center gap-1 rounded-sm text-fg underline decoration-line-strong underline-offset-[3px] outline-none hover:decoration-fg focus-visible:outline-2 focus-visible:outline-focus"
                            >
                              <ExternalLink className="size-3.5" />
                              {t("Open")}
                            </button>
                          ) : (
                            text
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      </div>

      <div className="flex min-h-9 flex-wrap items-center justify-between gap-3 text-sm text-fg-muted">
        <div className="min-w-0 flex-1">
          {loading ? (
            <div className="flex max-w-xs items-center gap-3">
              <span className="shrink-0 tabular-nums">
                {reading ? t("Reading details {done} of {total}", { done: reading.done, total: reading.total }) : t("Reading details…")}
              </span>
              {reading ? <ProgressBar aria-label={t("Reading details…")} value={reading.done} maxValue={reading.total} /> : null}
            </div>
          ) : null}
        </div>
        {pages > 1 ? (
          <div className="flex items-center gap-1">
            <Button isIconOnly size="xs" variant="ghost" aria-label={t("Previous page")} isDisabled={page === 0} onPress={() => onPage(page - 1)}>
              <ChevronLeft className="size-4" />
            </Button>
            <span className="tabular-nums">{t("Page {n} of {total}", { n: page + 1, total: pages })}</span>
            <Button isIconOnly size="xs" variant="ghost" aria-label={t("Next page")} isDisabled={page >= pages - 1} onPress={() => onPage(page + 1)}>
              <ChevronRight className="size-4" />
            </Button>
          </div>
        ) : null}
      </div>
    </div>
  );
}
