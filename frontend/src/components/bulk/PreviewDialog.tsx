import { Badge, Button, Checkbox, Dialog, HoldButton, Modal } from "krts.ui";
import { ArrowRight } from "lucide-react";
import { Fragment, useEffect, useMemo, useState } from "react";
import { useT } from "../../lib/i18n";
import type { BulkChange, BulkKind } from "../../lib/types";
import { fieldLabel } from "./common";

const SHOWN = 500;

interface Props {
  preview: { token: string; changes: BulkChange[] } | null;
  kind: BulkKind;
  applying: boolean;
  onApply: () => void;
  onClose: () => void;
}

function BeforeAfter({ before, after }: { before: string; after: string }) {
  return (
    <span className="inline-flex min-w-0 flex-wrap items-baseline gap-x-1.5">
      <span className="break-words text-fg-subtle line-through decoration-fg-subtle/40">{before || "—"}</span>
      <ArrowRight className="size-3 shrink-0 self-center text-fg-subtle" aria-label="→" />
      <span className="break-words font-medium text-fg">{after || "—"}</span>
    </span>
  );
}

/** Every change before it is made: listing by listing, each field's value before and after. */
export function PreviewDialog({ preview, kind, applying, onApply, onClose }: Props) {
  const { t, tn, lang } = useT();
  const [checked, setChecked] = useState(false);
  // Keep the last preview while the dialog animates out.
  const [shown, setShown] = useState(preview);
  useEffect(() => {
    if (preview) {
      setShown(preview);
      setChecked(false);
    }
  }, [preview]);

  const changes = shown?.changes ?? [];
  const n = changes.length;
  const isDelete = kind === "delete";

  // Field edits: how many listings each field changes on.
  const perField = useMemo(() => {
    const counts = new Map<string, { label: string; n: number }>();
    for (const c of changes) {
      for (const f of c.fields ?? []) {
        const entry = counts.get(f.key) ?? { label: fieldLabel(f, lang), n: 0 };
        entry.n += 1;
        counts.set(f.key, entry);
      }
    }
    return [...counts.values()];
  }, [changes, lang]);

  return (
    <Modal isOpen={!!preview} onOpenChange={(open) => !open && onClose()} size="lg" className="max-w-3xl">
      <Dialog
        className="max-h-[88vh]"
        title={tn(n, "{n} change", "{n} changes")}
        description={n ? t("Check them before they are made. Nothing has been sent to the CRM yet.") : undefined}
        footer={(close) => (
          <div className="flex w-full flex-col-reverse items-stretch gap-3 sm:flex-row sm:items-center sm:justify-between">
            {n ? (
              <Checkbox className="text-sm" isSelected={checked} onChange={setChecked}>
                {t("I checked these changes. They are made in the live CRM.")}
              </Checkbox>
            ) : (
              <span />
            )}
            <div className="flex justify-end gap-2">
              <Button size="sm" variant="secondary" onPress={close}>
                {t("Cancel")}
              </Button>
              {isDelete ? (
                <HoldButton
                  size="sm"
                  variant="danger"
                  isDisabled={!checked || !n || applying}
                  onConfirm={onApply}
                  hint={t("Hold to confirm")}
                  confirmedContent={null}
                >
                  {tn(n, "Hold to delete {n} listing", "Hold to delete {n} listings")}
                </HoldButton>
              ) : (
                <Button size="sm" variant="primary" isDisabled={!checked || !n} isPending={applying} onPress={onApply}>
                  {tn(n, "Apply {n} change", "Apply {n} changes")}
                </Button>
              )}
            </div>
          </div>
        )}
      >
        {n === 0 ? <p className="text-[15px] text-fg-muted">{t("Nothing would change on the selected listings.")}</p> : null}
        {perField.length ? (
          <div className="-mt-1 flex flex-wrap gap-1.5">
            {perField.map((f) => (
              <Badge key={f.label} className="tabular-nums">
                {f.label} · {f.n}
              </Badge>
            ))}
          </div>
        ) : null}
        {n ? (
          <div className="-mx-6 min-h-0 flex-1 overflow-y-auto border-y border-line-subtle px-6">
            <ul className="flex flex-col divide-y divide-line-subtle">
              {changes.slice(0, SHOWN).map((c) => (
                <li key={`${c.target}-${c.id}`} className="flex flex-col gap-1 py-2.5 text-sm">
                  <span className="truncate font-medium">{c.label}</span>
                  {c.fields?.length ? (
                    <dl className="grid grid-cols-[minmax(7rem,max-content)_minmax(0,1fr)] gap-x-4 gap-y-1 text-[13px]">
                      {c.fields.map((f) => (
                        <Fragment key={f.key}>
                          <dt className="truncate text-fg-muted">{fieldLabel(f, lang)}</dt>
                          <dd className="min-w-0">
                            <BeforeAfter before={f.before} after={f.after} />
                          </dd>
                        </Fragment>
                      ))}
                    </dl>
                  ) : isDelete ? (
                    <span className="text-[13px] text-danger">{t("will be deleted")}</span>
                  ) : (
                    <span className="text-[13px]">
                      <BeforeAfter before={c.before} after={c.after} />
                    </span>
                  )}
                </li>
              ))}
            </ul>
            {n > SHOWN ? <p className="py-2.5 text-sm text-fg-muted">{t("…and {n} more.", { n: n - SHOWN })}</p> : null}
          </div>
        ) : null}
      </Dialog>
    </Modal>
  );
}
