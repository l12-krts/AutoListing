import { Alert, Button, Card } from "@heroui/react";
import { ImageOff, Square } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useState } from "react";
import { elapsed, formatPrice, isUnreadAd } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Attention, Listing, Step } from "../lib/types";
import { StepList } from "./StepList";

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
      layout
      initial={{ opacity: 0, y: 18, scale: 0.96 }}
      animate={{ opacity: 1, y: 0, scale: 1 }}
      exit={{ opacity: 0 }}
      transition={{ type: "spring", stiffness: 260, damping: 26 }}
      className="flex items-center gap-3 rounded-xl bg-default p-2"
    >
      <div className="flex size-14 shrink-0 items-center justify-center overflow-hidden rounded-lg bg-surface">
        {photo ? (
          <img src={photo} alt="" className="size-full object-cover" loading="lazy" referrerPolicy="no-referrer" />
        ) : (
          <ImageOff className="size-5 text-muted" />
        )}
      </div>
      <div className="min-w-0 flex-1">
        <div className="truncate text-sm font-medium">
          {unread ? listing.source_url : listing.property_type_label}
          {listing.size_sqm ? `, ${listing.size_sqm} m²` : ""}
        </div>
        <div className={`truncate text-xs ${unread ? "text-danger" : "text-muted"}`}>
          {unread
            ? tx(listing.status_reason)
            : `${[listing.location.area, listing.location.subarea].filter(Boolean).join(" · ")} · ${listing.source_label}`}
        </div>
      </div>
      {unread ? null : <div className="shrink-0 text-sm font-semibold">{formatPrice(listing.price)}</div>}
    </motion.div>
  );
}

export function RunView({ title, feedLabel, feedHint, steps, listings, startedAt, onCancel, cancelling, attention }: Props) {
  const [, tick] = useState(0);
  useEffect(() => {
    const t = window.setInterval(() => tick((n) => n + 1), 1000);
    return () => window.clearInterval(t);
  }, []);

  const { t, tx, tn } = useT();
  const running = steps.find((s) => s.status === "running");
  const recent = listings.slice(-6).reverse();

  return (
    <motion.div
      initial={{ opacity: 0, y: 16 }}
      animate={{ opacity: 1, y: 0 }}
      className="mx-auto grid w-full max-w-5xl gap-6 lg:grid-cols-[1.1fr_1fr]"
    >
      <Card>
        <Card.Content className="flex flex-col gap-6 p-2">
          <div className="flex items-center">
            <div className="min-w-0">
              <h2 className="text-xl font-semibold">{title}</h2>
              <AnimatePresence mode="wait">
                <motion.p
                  key={running?.id || "working"}
                  initial={{ opacity: 0, y: 6 }}
                  animate={{ opacity: 1, y: 0 }}
                  exit={{ opacity: 0, y: -6 }}
                  className="text-muted"
                >
                  {running ? `${tx(running.label)}…` : t("Working…")}
                </motion.p>
              </AnimatePresence>
              <p className="mt-1 text-xs text-muted">
                {t("Running for {time}. You can leave this window open and do something else.", { time: elapsed(startedAt) })}
              </p>
            </div>
          </div>
          <AnimatePresence>
            {attention && (
              <motion.div initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}>
                <Alert status="warning">
                  <Alert.Indicator />
                  <Alert.Content>
                    <Alert.Title>{tx(attention.title)}</Alert.Title>
                    <Alert.Description>{tx(attention.message)}</Alert.Description>
                  </Alert.Content>
                </Alert>
              </motion.div>
            )}
          </AnimatePresence>
          <StepList steps={steps} />
          <div>
            <Button variant="danger-soft" size="sm" onPress={onCancel} isPending={cancelling}>
              <Square className="size-3.5" />
              {t("Stop")}
            </Button>
          </div>
        </Card.Content>
      </Card>

      <Card>
        <Card.Header>
          <Card.Title>
            <AnimatePresence mode="popLayout">
              <motion.span
                key={listings.length}
                initial={{ opacity: 0, y: -8 }}
                animate={{ opacity: 1, y: 0 }}
                className="inline-block"
              >
                {feedLabel ? feedLabel(listings.length) : tn(listings.length, "{n} private listing", "{n} private listings")}
              </motion.span>
            </AnimatePresence>
          </Card.Title>
          <Card.Description>{feedHint || t("Not filtered from CRM.")}</Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-2">
          {recent.length === 0 ? (
            <div className="flex flex-col gap-2">
              {[0, 1, 2].map((i) => (
                <motion.div
                  key={i}
                  className="h-[72px] rounded-xl bg-default"
                  animate={{ opacity: [0.35, 0.7, 0.35] }}
                  transition={{ duration: 1.6, repeat: Infinity, delay: i * 0.2 }}
                />
              ))}
            </div>
          ) : (
            <AnimatePresence initial={false}>
              {recent.map((l) => (
                <MiniListing key={l.uid} listing={l} />
              ))}
            </AnimatePresence>
          )}
        </Card.Content>
      </Card>
    </motion.div>
  );
}
