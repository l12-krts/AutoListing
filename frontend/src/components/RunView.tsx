import { Button, Card, Skeleton } from "krts.ui";
import { ImageOff, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { elapsed, formatPrice, isUnreadAd } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Attention, Listing, Step } from "../lib/types";
import { StepList } from "./StepList";
import { Callout, InfoTip } from "./ui";

interface Props {
  title: string;
  feedLabel?: (count: number) => string;
  feedHint?: string;
  steps: Step[];
  listings: Listing[];
  startedAt?: string;
  onCancel: () => void;
  cancelling: boolean;
  /** Something the user has to do now, e.g. answer a site's check (shown above the steps). */
  attention?: Attention | null;
}

function MiniListing({ listing }: { listing: Listing }) {
  const { tx } = useT();
  const photo = listing.images[0];
  const unread = isUnreadAd(listing);
  return (
    <motion.div
      layout="position"
      initial={{ opacity: 0, transform: "translateY(10px)" }}
      animate={{ opacity: 1, transform: "translateY(0px)" }}
      exit={{ opacity: 0 }}
      transition={{ type: "spring", duration: 0.45, bounce: 0.15 }}
      className="flex items-center gap-3 rounded-[12px] border border-line-subtle bg-bg p-2"
    >
      <div className="flex size-12 shrink-0 items-center justify-center overflow-hidden rounded-[8px] bg-surface">
        {photo ? (
          <img src={photo} alt="" className="size-full object-cover" loading="lazy" referrerPolicy="no-referrer" />
        ) : (
          <ImageOff className="size-4 text-fg-subtle" />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">
          {unread ? listing.source_url : listing.property_type_label}
          {listing.size_sqm ? `, ${listing.size_sqm} m²` : ""}
        </div>
        <div className={`truncate text-xs ${unread ? "text-danger" : "text-fg-muted"}`}>
          {unread
            ? tx(listing.status_reason)
            : `${[listing.location.area, listing.location.subarea].filter(Boolean).join(" · ")} · ${listing.source_label}`}
        </div>
      </div>
      {unread ? null : <div className="shrink-0 text-sm font-semibold tabular-nums">{formatPrice(listing.price)}</div>}
    </motion.div>
  );
}

export function RunView({ title, feedLabel, feedHint, steps, listings, startedAt, onCancel, cancelling, attention }: Props) {
  const [, tick] = useState(0);
  useEffect(() => {
    const timer = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(timer);
  }, []);

  const { t, tx, tn } = useT();
  const running = steps.find((s) => s.status === "running");
  const recent = listings.slice(-6).reverse();

  return (
    <div className="mx-auto grid w-full max-w-5xl items-start gap-5 lg:grid-cols-[1.1fr_1fr]">
      <Card className="flex flex-col gap-5 p-5 sm:p-6">
        <div className="flex items-start justify-between gap-4">
          <div className="min-w-0">
            <h2 className="text-xl font-semibold tracking-[-0.01em]">{title}</h2>
            <p className="mt-0.5 truncate text-fg-muted">{running ? `${tx(running.label)}…` : t("Working…")}</p>
          </div>
          <div className="flex shrink-0 items-center gap-1 pt-1 text-sm text-fg-muted tabular-nums">
            {elapsed(startedAt)}
            <InfoTip>{t("You can leave this window open and do something else.")}</InfoTip>
          </div>
        </div>
        <AnimatePresence>
          {attention && (
            <motion.div
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: "auto" }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.25, ease: [0.23, 1, 0.32, 1] }}
              className="overflow-hidden"
            >
              <Callout tone="warning" title={tx(attention.title)}>
                {tx(attention.message)}
              </Callout>
            </motion.div>
          )}
        </AnimatePresence>
        <StepList steps={steps} />
        <div>
          <Button size="sm" variant="secondary" onPress={onCancel} isPending={cancelling} startContent={<Square className="size-3.5" />}>
            {t("Stop")}
          </Button>
        </div>
      </Card>

      <Card className="flex flex-col gap-4 p-5 sm:p-6">
        <div className="flex items-center gap-1.5">
          <h3 className="font-semibold tabular-nums">
            {feedLabel ? feedLabel(listings.length) : tn(listings.length, "{n} private listing", "{n} private listings")}
          </h3>
          <InfoTip>{feedHint || t("Not filtered from CRM.")}</InfoTip>
        </div>
        <div className="flex flex-col gap-2">
          {recent.length === 0 ? (
            [0, 1, 2].map((i) => <Skeleton key={i} className="h-[66px] rounded-[12px]" />)
          ) : (
            <AnimatePresence initial={false}>
              {recent.map((l) => (
                <MiniListing key={l.uid} listing={l} />
              ))}
            </AnimatePresence>
          )}
        </div>
      </Card>
    </div>
  );
}
