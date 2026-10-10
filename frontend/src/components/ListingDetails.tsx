import { Button, Chip, Modal, Spinner, Tabs } from "@heroui/react";
import { Copy, ExternalLink, House } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { copyText, formatNumber, formatPhone, formatPrice, formatSize, openExternal } from "../lib/format";
import type { Listing } from "../lib/types";
import { useApp } from "./AppContext";
import { StatusChip } from "./ListingCard";

function Row({ label, value }: { label: string; value?: string | number | null }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="flex justify-between gap-4 border-b border-separator py-1.5 text-sm last:border-0">
      <span className="text-muted">{label}</span>
      <span className="text-right font-medium">{value}</span>
    </div>
  );
}

function Json({ value }: { value: unknown }) {
  const text = JSON.stringify(value, null, 2);
  return (
    <div className="relative">
      <Button size="sm" variant="ghost" className="absolute top-2 right-2" onPress={() => copyText(text)}>
        <Copy className="size-3.5" />
        Copy
      </Button>
      <pre className="max-h-[50vh] overflow-auto rounded-lg bg-default p-3 text-xs">{text}</pre>
    </div>
  );
}

interface Props {
  jobId: string | null;
  listing: Listing | null;
  onClose: () => void;
}

export function ListingDetails({ jobId, listing, onClose }: Props) {
  const { devMode, meta, showError } = useApp();
  const [raw, setRaw] = useState<Record<string, unknown> | null>(null);
  const [loadingRaw, setLoadingRaw] = useState(false);

  useEffect(() => {
    setRaw(null);
  }, [listing?.uid]);

  const loadRaw = async () => {
    if (!jobId || !listing || raw) return;
    setLoadingRaw(true);
    try {
      setRaw(await api.listingRaw(jobId, listing.uid));
    } catch (err) {
      showError(err);
    } finally {
      setLoadingRaw(false);
    }
  };

  const features = Object.entries(listing?.features || {})
    .filter(([, on]) => on)
    .map(([key]) => meta?.feature_labels?.[key] || key);

  return (
    <Modal.Backdrop isOpen={!!listing} onOpenChange={(open) => !open && onClose()}>
      <Modal.Container size="lg" scroll="inside">
        <Modal.Dialog className="sm:max-w-3xl">
          <Modal.CloseTrigger />
          {listing ? (
            <>
              <Modal.Header>
                <Modal.Icon className="bg-accent-soft text-accent">
                  <House className="size-5" />
                </Modal.Icon>
                <Modal.Heading>
                  {listing.property_type_label} · {formatSize(listing.size_sqm)} · {formatPrice(listing.price)}
                </Modal.Heading>
              </Modal.Header>
              <Modal.Body>
                <div className="mb-3 flex flex-wrap items-center gap-2">
                  <StatusChip listing={listing} />
                  <Chip size="sm">{listing.source_label}</Chip>
                  {listing.status_reason ? <span className="text-sm text-muted">{listing.status_reason}</span> : null}
                </div>
                <Tabs onSelectionChange={(key) => key === "dev" && loadRaw()}>
                  <Tabs.ListContainer>
                    <Tabs.List aria-label="Listing details">
                      <Tabs.Tab id="overview">
                        Overview
                        <Tabs.Indicator />
                      </Tabs.Tab>
                      <Tabs.Tab id="owner">
                        Owner & CRM
                        <Tabs.Indicator />
                      </Tabs.Tab>
                      {devMode ? (
                        <Tabs.Tab id="dev">
                          Raw data
                          <Tabs.Indicator />
                        </Tabs.Tab>
                      ) : null}
                    </Tabs.List>
                  </Tabs.ListContainer>

                  <Tabs.Panel id="overview" className="flex flex-col gap-4 pt-4">
                    {listing.images.length > 0 ? (
                      <div className="flex gap-2 overflow-x-auto pb-1">
                        {listing.images.slice(0, 12).map((src) => (
                          <img
                            key={src}
                            src={src}
                            alt=""
                            className="h-28 w-40 shrink-0 rounded-lg object-cover"
                            loading="lazy"
                            referrerPolicy="no-referrer"
                          />
                        ))}
                      </div>
                    ) : null}
                    <div className="grid gap-x-8 sm:grid-cols-2">
                      <div>
                        <Row label="Purpose" value={listing.transaction === "sale" ? "Sale" : "Rent"} />
                        <Row label="Area" value={[listing.location.subarea, listing.location.area].filter(Boolean).join(", ")} />
                        <Row label="Address" value={listing.location.street ? `${listing.location.street} ${listing.location.street_no || ""}`.trim() : null} />
                        <Row label="Postcode" value={listing.location.zipcode} />
                        <Row label="Size" value={formatSize(listing.size_sqm)} />
                        <Row label="Price" value={formatPrice(listing.price)} />
                        <Row label="Price / m²" value={listing.price && listing.size_sqm ? formatPrice(Math.round(listing.price / listing.size_sqm)) : null} />
                        <Row label="Plot" value={listing.plot_area ? formatSize(listing.plot_area) : null} />
                      </div>
                      <div>
                        <Row label="Bedrooms" value={listing.bedrooms} />
                        <Row label="Bathrooms" value={listing.bathrooms} />
                        <Row label="WC" value={listing.wc} />
                        <Row label="Floor" value={listing.floor} />
                        <Row label="Levels" value={listing.levels} />
                        <Row label="Built" value={listing.under_construction ? "Under construction" : listing.year_built} />
                        <Row label="Renovated" value={listing.renovation_year} />
                        <Row label="Condition" value={listing.condition} />
                        <Row label="Energy class" value={listing.energy_class} />
                        <Row label="Heating" value={[listing.heating_type, listing.heating_medium].filter(Boolean).join(" · ")} />
                        <Row label="Parking" value={listing.parking} />
                        <Row label="Furnished" value={listing.furnished} />
                        <Row label="Monthly fees" value={listing.monthly_fees ? `${formatNumber(listing.monthly_fees)} €` : null} />
                      </div>
                    </div>
                    {features.length > 0 ? (
                      <div className="flex flex-wrap gap-1.5">
                        {features.map((f) => (
                          <Chip key={f} size="sm" variant="soft">
                            {f}
                          </Chip>
                        ))}
                      </div>
                    ) : null}
                    {listing.description ? (
                      <p className="text-sm whitespace-pre-line">{listing.description}</p>
                    ) : (
                      <p className="text-sm text-muted">The ad has no description.</p>
                    )}
                    {listing.warnings.length > 0 ? (
                      <ul className="list-disc pl-5 text-sm text-warning">
                        {listing.warnings.map((w) => (
                          <li key={w}>{w}</li>
                        ))}
                      </ul>
                    ) : null}
                  </Tabs.Panel>

                  <Tabs.Panel id="owner" className="flex flex-col gap-1 pt-4">
                    <Row label="Owner" value={listing.owner.name || "Private owner (name not published)"} />
                    <Row label="Phone" value={formatPhone(listing.owner.phone) || "Not published"} />
                    <Row label="E-mail" value={listing.owner.email} />
                    <Row label="CRM location" value={listing.crm.location_label} />
                    <Row
                      label="CRM contact"
                      value={
                        listing.crm.customer_id
                          ? `#${listing.crm.customer_id}${listing.crm.customer_created ? " (new)" : " (existing)"}`
                          : listing.crm.existing_customer_id
                            ? `Already in CRM: ${listing.crm.existing_customer_name || ""} #${listing.crm.existing_customer_id}`
                            : "Will be created"
                      }
                    />
                    <Row label="CRM listing" value={listing.crm.listing_code ? `Code ${listing.crm.listing_code}` : null} />
                    <Row label="Photos uploaded" value={listing.crm.listing_code ? listing.crm.photos_uploaded : null} />
                    <Row label="Status in CRM" value="Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)" />
                  </Tabs.Panel>

                  {devMode ? (
                    <Tabs.Panel id="dev" className="flex flex-col gap-3 pt-4">
                      {loadingRaw ? <Spinner /> : null}
                      {raw ? (
                        <>
                          {(raw.raw as Record<string, unknown>)?.crm_payload ? (
                            <>
                              <h4 className="font-medium">CRM payload</h4>
                              <Json value={(raw.raw as Record<string, unknown>).crm_payload} />
                            </>
                          ) : null}
                          <h4 className="font-medium">Processed listing</h4>
                          <Json value={{ ...raw, raw: undefined }} />
                          <h4 className="font-medium">Scraped data</h4>
                          <Json value={raw.raw} />
                        </>
                      ) : null}
                    </Tabs.Panel>
                  ) : null}
                </Tabs>
              </Modal.Body>
              <Modal.Footer>
                <Button variant="secondary" onPress={() => openExternal(listing.source_url)}>
                  <ExternalLink className="size-4" />
                  Original ad
                </Button>
                {listing.crm.url ? (
                  <Button onPress={() => openExternal(listing.crm.url)}>
                    <ExternalLink className="size-4" />
                    Open in CRM
                  </Button>
                ) : (
                  <Button slot="close">Close</Button>
                )}
              </Modal.Footer>
            </>
          ) : null}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
