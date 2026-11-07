import { Button, Card } from "@heroui/react";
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
    <motion.div initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} className="mx-auto flex w-full max-w-3xl flex-col gap-6">
      <div className="flex flex-col items-center gap-3 text-center">
        <motion.div
          initial={{ scale: 0.3, rotate: -20, opacity: 0 }}
          animate={{ scale: 1, rotate: 0, opacity: 1 }}
          transition={{ type: "spring", stiffness: 260, damping: 14 }}
          className={`flex size-20 items-center justify-center rounded-full ${failed.length ? "bg-warning-soft text-warning" : "bg-success-soft text-success"}`}
        >
          {failed.length ? <TriangleAlert className="size-10" /> : <CircleCheck className="size-10" />}
        </motion.div>
        <h2 className="text-2xl font-semibold">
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
        <p className="text-muted">
          {failed.length
            ? t("{n} could not be added. Open them to see why, or try again.", { n: failed.length })
            : t("Everything went through. They are marked as \"Ιδιωτικό-Εμπιστευτικό\".")}
        </p>
      </div>

      <Card>
        <Card.Content className="flex flex-col divide-y divide-separator">
          {done.map((l, i) => (
            <motion.div
              key={l.uid}
              initial={{ opacity: 0, x: -10 }}
              animate={{ opacity: 1, x: 0 }}
              transition={{ delay: 0.05 * i }}
              className="flex items-center gap-3 py-3"
            >
              <div className="min-w-0 flex-1">
                <button type="button" className="max-w-full truncate text-left font-medium hover:underline" onClick={() => onOpen(l)}>
                  {listingName(l)}
                </button>
                <div className="text-sm text-muted">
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
                <Button size="sm" variant="tertiary" onPress={() => openExternal(l.crm.url)}>
                  <ExternalLink className="size-4" />
                  {t("Open")}
                </Button>
              ) : null}
            </motion.div>
          ))}
        </Card.Content>
      </Card>

      <div className="flex justify-center gap-3">
        {failed.length || remaining ? (
          <Button variant="secondary" onPress={onBack}>
            {remaining ? t("Review the remaining {n}", { n: remaining }) : t("Back to the list")}
          </Button>
        ) : null}
        <Button onPress={onNewSearch}>
          {manual ? <Link2 className="size-4" /> : <RotateCcw className="size-4" />}
          {manual ? t("Upload more links") : t("New search")}
        </Button>
      </div>
    </motion.div>
  );
}
