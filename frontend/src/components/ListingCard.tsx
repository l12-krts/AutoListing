import { Badge, Button, Card, Checkbox, cn, Tooltip, TooltipTrigger } from "krts.ui";
import { Bath, BedDouble, CalendarDays, ExternalLink, ImageOff, Layers, Phone, User } from "lucide-react";
import { Focusable } from "react-aria-components";
import { formatPhone, formatPrice, openExternal } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Listing } from "../lib/types";

type BadgeTone = "neutral" | "solid" | "success" | "warning" | "danger";

export function StatusChip({ listing }: { listing: Listing }) {
  const { t, tx } = useT();
  const map: Record<Listing["status"], { tone: BadgeTone; label: string }> = {
    found: { tone: "neutral", label: t("Ready") },
    duplicate: { tone: "neutral", label: t("Already in CRM") },
    invalid: { tone: "warning", label: t("Missing data") },
    submitting: { tone: "neutral", label: t("Adding…") },
    submitted: { tone: "success", label: t("Added") },
    updated: { tone: "success", label: t("Updated") },
    failed: { tone: "danger", label: t("Failed") },
    skipped: { tone: "neutral", label: t("Dry run") },
  };
  const s =
    listing.status === "found" && listing.crm.existing_listing_code ? { tone: "solid" as const, label: t("Update") } : map[listing.status];
  const reason = tx(listing.status_reason);
  const chip = (
    <Badge tone={s.tone} dot={listing.status === "submitting"}>
      {s.label}
    </Badge>
  );
  if (!reason) return chip;
  return (
    <TooltipTrigger delay={250}>
      <Focusable>
        <span tabIndex={0} className="inline-flex rounded-full outline-none focus-visible:outline-2 focus-visible:outline-focus">
          {chip}
        </span>
      </Focusable>
      <Tooltip>{reason}</Tooltip>
    </TooltipTrigger>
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
  const dim = listing.status === "duplicate" || listing.status === "invalid";
  return (
    <Card
      className={cn(
        "flex h-full flex-col overflow-hidden p-0 transition-[border-color,box-shadow,opacity] duration-200 ease-out",
        "starting:opacity-0",
        selected && selectable ? "border-primary-line/60 shadow-float" : "",
        dim ? "opacity-70" : "",
      )}
    >
      <div className="relative h-40 w-full bg-surface">
        {photo ? (
          <img src={photo} alt="" className="size-full object-cover" loading="lazy" referrerPolicy="no-referrer" />
        ) : (
          <div className="flex size-full items-center justify-center text-fg-subtle">
            <ImageOff className="size-6" />
          </div>
        )}
        <div className="absolute top-2 left-2 flex flex-wrap gap-1.5">
          <Badge tone="solid">{listing.source_label}</Badge>
          {listing.older_ad ? <Badge tone="warning" className="bg-bg">{t("Older ad, changed")}</Badge> : null}
          {listing.images.length > 1 ? <Badge className="bg-bg/90">{t("{n} photos", { n: listing.images.length })}</Badge> : null}
        </div>
        {selectable ? (
          <div className="absolute top-2 right-2 rounded-[9px] bg-bg/95 p-1 shadow-control">
            <Checkbox aria-label={t("Add this listing")} isSelected={selected} onChange={onSelectedChange} />
          </div>
        ) : null}
      </div>
      <div className="flex flex-1 flex-col gap-3 p-4">
        <div className="flex items-start justify-between gap-2">
          <div className="min-w-0">
            <h3 className="truncate font-semibold">
              {listing.property_type_label}
              {listing.size_sqm ? ` · ${listing.size_sqm} m²` : ""}
            </h3>
            <p className="truncate text-sm text-fg-muted">
              {[listing.location.subarea, listing.location.area].filter(Boolean).join(", ") || "—"}
            </p>
          </div>
          <StatusChip listing={listing} />
        </div>
        <div className="text-xl font-semibold tracking-[-0.01em] tabular-nums">{formatPrice(listing.price)}</div>
        <div className="flex flex-wrap gap-x-4 gap-y-1 text-sm text-fg-muted">
          {listing.bedrooms != null ? (
            <span className="inline-flex items-center gap-1" title={t("Bedrooms")}>
              <BedDouble className="size-4" /> {listing.bedrooms}
            </span>
          ) : null}
          {listing.bathrooms != null ? (
            <span className="inline-flex items-center gap-1" title={t("Bathrooms")}>
              <Bath className="size-4" /> {listing.bathrooms}
            </span>
          ) : null}
          {listing.floor ? (
            <span className="inline-flex items-center gap-1" title={t("Floor")}>
              <Layers className="size-4" /> {listing.floor}
            </span>
          ) : null}
          {listing.year_built ? (
            <span className="inline-flex items-center gap-1" title={t("Built")}>
              <CalendarDays className="size-4" /> {listing.year_built}
            </span>
          ) : null}
        </div>
        <div className="flex flex-col gap-0.5 text-sm">
          <span className="inline-flex items-center gap-1.5 truncate">
            <User className="size-4 shrink-0 text-fg-subtle" />
            {owner.name || t("Private owner")}
          </span>
          {owner.phone ? (
            <span className="inline-flex items-center gap-1.5 tabular-nums">
              <Phone className="size-4 shrink-0 text-fg-subtle" />
              {formatPhone(owner.phone)}
            </span>
          ) : null}
        </div>
        <div className="mt-auto flex gap-2 pt-1">
          <Button size="sm" variant="secondary" onPress={onOpen}>
            {t("Details")}
          </Button>
          {listing.crm.url ? (
            <Button size="sm" variant="ghost" onPress={() => openExternal(listing.crm.url)} startContent={<ExternalLink className="size-4" />}>
              {t("Open in CRM")}
            </Button>
          ) : (
            <Button size="sm" variant="ghost" onPress={() => openExternal(listing.source_url)} startContent={<ExternalLink className="size-4" />}>
              {t("Original ad")}
            </Button>
          )}
        </div>
      </div>
    </Card>
  );
}
