import { Button, Card, Checkbox, Chip, Tooltip } from "@heroui/react";
import { Bath, BedDouble, CalendarDays, ExternalLink, ImageOff, Info, Layers, Phone, User } from "lucide-react";
import { motion } from "motion/react";
import { formatPhone, formatPrice, openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Listing } from "../lib/types";

export function StatusChip({ listing }: { listing: Listing }) {
  const { t, tx } = useT();
  const map: Record<Listing["status"], { color: "default" | "accent" | "success" | "warning" | "danger"; label: string }> = {
    found: { color: "accent", label: t("Ready") },
    duplicate: { color: "default", label: t("Already in CRM") },
    invalid: { color: "warning", label: t("Missing data") },
    submitting: { color: "accent", label: t("Adding…") },
    submitted: { color: "success", label: t("Added") },
    updated: { color: "success", label: t("Updated") },
    failed: { color: "danger", label: t("Failed") },
    skipped: { color: "default", label: t("Dry run") },
  };
  const s =
    listing.status === "found" && listing.crm.existing_listing_code ? { color: "accent" as const, label: t("Update") } : map[listing.status];
  const chip = (
    <Chip size="sm" color={s.color} variant={listing.status === "submitted" || listing.status === "updated" ? "primary" : "soft"}>
      {s.label}
    </Chip>
  );
  const reason = tx(listing.status_reason);
  if (!reason) return chip;
  return (
    <Tooltip delay={200}>
      <Tooltip.Trigger>
        <span className="inline-flex">{chip}</span>
      </Tooltip.Trigger>
      <Tooltip.Content>{reason}</Tooltip.Content>
    </Tooltip>
  );
}

interface Props {
  listing: Listing;
  selectable: boolean;
  selected: boolean;
  onSelectedChange: (on: boolean) => void;
  onOpen: () => void;
}

export function ListingCard({ listing, selectable, selected, onSelectedChange, onOpen }: Props) {
  const { t } = useT();
  const photo = listing.images[0];
  const owner = listing.owner;
  return (
    <motion.div layout initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, scale: 0.97 }}>
      <Card className={`h-full overflow-hidden p-0 ${listing.status === "duplicate" || listing.status === "invalid" ? "opacity-70" : ""}`}>
        <div className="relative h-40 w-full bg-default">
          {photo ? (
            <img src={photo} alt="" className="size-full object-cover" loading="lazy" referrerPolicy="no-referrer" />
          ) : (
            <div className="flex size-full items-center justify-center text-muted">
              <ImageOff className="size-6" />
            </div>
          )}
          <div className="absolute top-2 left-2 flex gap-1.5">
            <Chip size="sm" variant="primary">
              {listing.source_label}
            </Chip>
            {listing.older_ad ? (
              <Chip size="sm" variant="secondary" color="warning">
                {t("Older ad, changed")}
              </Chip>
            ) : null}
            {listing.images.length > 1 ? (
              <Chip size="sm" variant="secondary">
                {t("{n} photos", { n: listing.images.length })}
              </Chip>
            ) : null}
          </div>
          {selectable ? (
            <div className="absolute top-2 right-2 rounded-lg bg-surface p-1">
              <Checkbox aria-label={t("Add this listing")} isSelected={selected} onChange={onSelectedChange}>
                <Checkbox.Content>
                  <Checkbox.Control>
                    <Checkbox.Indicator />
                  </Checkbox.Control>
                </Checkbox.Content>
              </Checkbox>
            </div>
          ) : null}
        </div>
        <Card.Header className="px-4 pt-3">
          <div className="flex items-start justify-between gap-2">
            <Card.Title className="text-base">
              {listing.property_type_label}
              {listing.size_sqm ? ` · ${listing.size_sqm} m²` : ""}
            </Card.Title>
            <StatusChip listing={listing} />
          </div>
          <Card.Description>
            {[listing.location.subarea, listing.location.area].filter(Boolean).join(", ") || "—"}
          </Card.Description>
        </Card.Header>
        <Card.Content className="flex flex-col gap-3 px-4">
          <div className="text-xl font-semibold">{formatPrice(listing.price)}</div>
          <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-muted">
            {listing.bedrooms != null ? (
              <span className="inline-flex items-center gap-1">
                <BedDouble className="size-4" /> {listing.bedrooms}
              </span>
            ) : null}
            {listing.bathrooms != null ? (
              <span className="inline-flex items-center gap-1">
                <Bath className="size-4" /> {listing.bathrooms}
              </span>
            ) : null}
            {listing.floor ? (
              <span className="inline-flex items-center gap-1">
                <Layers className="size-4" /> {listing.floor}
              </span>
            ) : null}
            {listing.year_built ? (
              <span className="inline-flex items-center gap-1">
                <CalendarDays className="size-4" /> {listing.year_built}
              </span>
            ) : null}
          </div>
          <div className="flex flex-col gap-0.5 text-sm">
            <span className="inline-flex items-center gap-1.5">
              <User className="size-4 text-muted" />
              {owner.name || t("Private owner")}
            </span>
            {owner.phone ? (
              <span className="inline-flex items-center gap-1.5">
                <Phone className="size-4 text-muted" />
                {formatPhone(owner.phone)}
              </span>
            ) : null}
          </div>
        </Card.Content>
        <Card.Footer className="mt-auto gap-2 px-4 pb-4">
          <Button size="sm" variant="secondary" onPress={onOpen}>
            <Info className="size-4" />
            {t("Details")}
          </Button>
          {listing.crm.url ? (
            <Button size="sm" variant="tertiary" onPress={() => openExternal(listing.crm.url)}>
              <ExternalLink className="size-4" />
              {t("Open in CRM")}
            </Button>
          ) : (
            <Button size="sm" variant="ghost" onPress={() => openExternal(listing.source_url)}>
              <ExternalLink className="size-4" />
              {t("Original ad")}
            </Button>
          )}
        </Card.Footer>
      </Card>
    </motion.div>
  );
}
