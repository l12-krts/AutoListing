import { Button, Card } from "krts.ui";
import { CircleCheck, ExternalLink, Link2, RotateCcw, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { formatPrice, isUnreadAd, listingName, openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Listing } from "../lib/types";
import { StatusChip } from "./ListingCard";

interface Props {
  listings: Listing[];
  onOpen: (l: Listing) => void;
  onNewSearch: () => void;
  onBack: () => void;
  /** A manual upload: the main button pastes more links instead of starting a new search. */
  manual?: boolean;
}

export function DoneView({ listings, onOpen, onNewSearch, onBack, manual }: Props) {
  const { t, tx, tn } = useT();
  const done = listings.filter((l) => ["submitted", "updated", "failed", "skipped"].includes(l.status));
  const added = done.filter((l) => l.status === "submitted");
  const updated = done.filter((l) => l.status === "updated");
  const failed = done.filter((l) => l.status === "failed");
  const remaining = listings.filter((l) => l.status === "found").length;

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <div className="flex flex-col items-center gap-3 text-center">
        {/* A rare, celebratory moment: a little spring is welcome here. */}
        <motion.div
          initial={{ opacity: 0, transform: "scale(0.6)" }}
          animate={{ opacity: 1, transform: "scale(1)" }}
          transition={{ type: "spring", duration: 0.55, bounce: 0.3 }}
          className={`flex size-16 items-center justify-center rounded-full ${failed.length ? "bg-warning/10 text-warning" : "bg-success/10 text-success"}`}
        >
          {failed.length ? <TriangleAlert className="size-8" /> : <CircleCheck className="size-8" />}
        </motion.div>
        <h2 className="text-2xl font-semibold tracking-[-0.015em]">
          {added.length && updated.length
            ? t("{added} added and {updated} updated in your CRM", { added: added.length, updated: updated.length })
            : added.length
              ? tn(added.length, "{n} listing added to your CRM", "{n} listings added to your CRM")
              : updated.length
                ? tn(updated.length, "{n} listing updated in your CRM", "{n} listings updated in your CRM")
                : failed.length
                  ? t("Nothing was added")
                  : t("Done")}
        </h2>
        <p className="text-fg-muted">
          {failed.length
            ? t("{n} could not be added. Open them to see why, or try again.", { n: failed.length })
            : t("Everything went through. They are marked as \"Ιδιωτικό-Εμπιστευτικό\".")}
        </p>
      </div>

      <Card className="flex flex-col divide-y divide-line-subtle px-5 py-1">
        {done.map((l) => (
          <div key={l.uid} className="flex items-center gap-3 py-3">
            <div className="min-w-0 flex-1">
              <button
                type="button"
                className="max-w-full truncate rounded-sm text-left font-medium underline-offset-[3px] outline-none hover:underline focus-visible:outline-2 focus-visible:outline-focus"
                onClick={() => onOpen(l)}
              >
                {listingName(l)}
              </button>
              <div className="truncate text-sm text-fg-muted">
                {isUnreadAd(l) ? "" : `${formatPrice(l.price)} · `}
                {l.source_label}
                {l.crm.listing_code
                  ? ` · ${t("Code {code}", { code: l.crm.listing_code })} · ${t("{n} photos", { n: l.crm.photos_uploaded })}`
                  : ""}
                {l.status === "failed" ? ` · ${tx(l.status_reason)}` : ""}
              </div>
            </div>
            <StatusChip listing={l} />
            {l.crm.url ? (
              <Button size="xs" variant="ghost" onPress={() => openExternal(l.crm.url)} startContent={<ExternalLink className="size-3.5" />}>
                {t("Open")}
              </Button>
            ) : null}
          </div>
        ))}
      </Card>

      <div className="flex justify-center gap-2">
        {failed.length || remaining ? (
          <Button size="sm" variant="secondary" onPress={onBack}>
            {remaining ? t("Review the remaining {n}", { n: remaining }) : t("Back to the list")}
          </Button>
        ) : null}
        <Button
          size="sm"
          variant="primary"
          onPress={onNewSearch}
          startContent={manual ? <Link2 className="size-4" /> : <RotateCcw className="size-4" />}
        >
          {manual ? t("Upload more links") : t("New search")}
        </Button>
      </div>
    </div>
  );
}
