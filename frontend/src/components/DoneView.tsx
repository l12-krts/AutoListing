import { Button, Card } from "@heroui/react";
import { CircleCheck, ExternalLink, RotateCcw, TriangleAlert } from "lucide-react";
import { motion } from "motion/react";
import { formatPrice, openExternal, plural } from "../lib/format";
import type { Listing } from "../lib/types";
import { StatusChip } from "./ListingCard";

interface Props {
  listings: Listing[];
  onOpen: (l: Listing) => void;
  onNewSearch: () => void;
  onBack: () => void;
}

export function DoneView({ listings, onOpen, onNewSearch, onBack }: Props) {
  const done = listings.filter((l) => ["submitted", "failed", "skipped"].includes(l.status));
  const added = done.filter((l) => l.status === "submitted");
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
          {added.length
            ? `${plural(added.length, "listing", "listings")} added to your CRM`
            : failed.length
              ? "Nothing was added"
              : "Done"}
        </h2>
        <p className="text-muted">
          {failed.length
            ? `${failed.length} could not be added. Open them to see why, or try again.`
            : "Everything went through. They are marked as Ιδιωτικό-Εμπιστευτικό."}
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
                <button type="button" className="truncate text-left font-medium hover:underline" onClick={() => onOpen(l)}>
                  {l.property_type_label}, {l.size_sqm} m² · {[l.location.subarea, l.location.area].filter(Boolean).join(", ")}
                </button>
                <div className="text-sm text-muted">
                  {formatPrice(l.price)} · {l.source_label}
                  {l.crm.listing_code ? ` · Code ${l.crm.listing_code} · ${l.crm.photos_uploaded} photos` : ""}
                  {l.status === "failed" ? ` · ${l.status_reason}` : ""}
                </div>
              </div>
              <StatusChip listing={l} />
              {l.crm.url ? (
                <Button size="sm" variant="tertiary" onPress={() => openExternal(l.crm.url)}>
                  <ExternalLink className="size-4" />
                  Open
                </Button>
              ) : null}
            </motion.div>
          ))}
        </Card.Content>
      </Card>

      <div className="flex justify-center gap-3">
        {failed.length || remaining ? (
          <Button variant="secondary" onPress={onBack}>
            {remaining ? `Review the remaining ${remaining}` : "Back to the list"}
          </Button>
        ) : null}
        <Button onPress={onNewSearch}>
          <RotateCcw className="size-4" />
          New search
        </Button>
      </div>
    </motion.div>
  );
}
