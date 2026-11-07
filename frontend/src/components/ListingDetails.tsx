import { Button, Chip, Modal, Spinner, Tabs } from "@heroui/react";
import { Copy, ExternalLink, House } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { copyText, formatDate, formatNumber, formatPhone, formatPrice, formatSize, openExternal, salutation } from "../lib/format";
import { useT } from "../lib/i18n";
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
  const { t } = useT();
  const text = JSON.stringify(value, null, 2);
  return (
    <div className="relative">
      <Button size="sm" variant="ghost" className="absolute top-2 right-2" onPress={() => copyText(text)}>
        <Copy className="size-3.5" />
        {t("Copy")}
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
  const { t, tx } = useT();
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
                  {tx(listing.status_reason) ? <span className="text-sm text-muted">{tx(listing.status_reason)}</span> : null}
                </div>
                <Tabs onSelectionChange={(key) => key === "dev" && loadRaw()}>
                  <Tabs.ListContainer>
                    <Tabs.List aria-label={t("Listing details")}>
                      <Tabs.Tab id="overview">
                        {t("Overview")}
                        <Tabs.Indicator />
                      </Tabs.Tab>
                      <Tabs.Tab id="owner">
                        {t("Owner & CRM")}
                        <Tabs.Indicator />
                      </Tabs.Tab>
                      {devMode ? (
                        <Tabs.Tab id="dev">
                          {t("Raw data")}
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
                        <Row label={t("Purpose")} value={listing.transaction === "sale" ? t("Sale") : t("Rent")} />
                        <Row label={t("Area")} value={[listing.location.subarea, listing.location.area].filter(Boolean).join(", ")} />
                        <Row label={t("Address")} value={listing.location.street ? `${listing.location.street} ${listing.location.street_no || ""}`.trim() : null} />
                        <Row label={t("Postcode")} value={listing.location.zipcode} />
                        <Row label={t("Size")} value={formatSize(listing.size_sqm)} />
                        <Row label={t("Price")} value={formatPrice(listing.price)} />
                        <Row label={t("Price / m²")} value={listing.price && listing.size_sqm ? formatPrice(Math.round(listing.price / listing.size_sqm)) : null} />
                        <Row label={t("Plot")} value={listing.plot_area ? formatSize(listing.plot_area) : null} />
                        <Row label={t("Ad created")} value={formatDate(listing.created_at)} />
                      </div>
                      <div>
                        <Row label={t("Bedrooms")} value={listing.bedrooms} />
                        <Row label={t("Bathrooms")} value={listing.bathrooms} />
                        <Row label={t("WC")} value={listing.wc} />
                        <Row label={t("Kitchens")} value={listing.kitchens} />
                        <Row label={t("Living rooms")} value={listing.living_rooms} />
                        <Row label={t("Floor")} value={listing.floor} />
                        <Row label={t("Levels")} value={listing.levels} />
                        <Row label={t("Built")} value={listing.under_construction ? t("Under construction") : listing.year_built} />
                        <Row label={t("Renovated")} value={listing.renovation_year} />
                        <Row label={t("Condition")} value={listing.condition} />
                        <Row label={t("Energy class")} value={listing.energy_class} />
                        <Row label={t("Heating")} value={[listing.heating_type, listing.heating_medium].filter(Boolean).join(" · ")} />
                        <Row label={t("Parking")} value={listing.parking} />
                        <Row label={t("Furnished")} value={listing.furnished} />
                        <Row label={t("Monthly fees")} value={listing.monthly_fees ? `${formatNumber(listing.monthly_fees)} €` : null} />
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
                      <p className="text-sm text-muted">{t("The ad has no description.")}</p>
                    )}
                    {listing.warnings.length > 0 ? (
                      <ul className="list-disc pl-5 text-sm text-warning">
                        {listing.warnings.map((w) => (
                          <li key={tx(w)}>{tx(w)}</li>
                        ))}
                      </ul>
                    ) : null}
                  </Tabs.Panel>

                  <Tabs.Panel id="owner" className="flex flex-col gap-1 pt-4">
                    <Row label={t("Owner")} value={listing.owner.name || t("Private owner (name not published)")} />
                    <Row label={t("Phone")} value={formatPhone(listing.owner.phone) || t("Not published")} />
                    <Row label={t("E-mail")} value={listing.owner.email} />
                    <Row label={t("CRM location")} value={listing.crm.location_label} />
                    <Row
                      label={t("CRM contact")}
                      value={
                        listing.crm.customer_id
                          ? `#${listing.crm.customer_id} ${listing.crm.customer_created ? t("(new)") : t("(existing)")}`
                          : listing.crm.existing_customer_id
                            ? t("Already in CRM: {name} #{id}", {
                                name: listing.crm.existing_customer_name || "",
                                id: listing.crm.existing_customer_id,
                              })
                            : listing.crm.new_contact_name
                              ? t("Will be created as {name}", { name: listing.crm.new_contact_name })
                              : t("Will be created")
                      }
                    />
                    {!listing.crm.existing_customer_id && !listing.crm.customer_id && listing.crm.new_contact_name ? (
                      <Row label={t("Salutation")} value={salutation(listing.owner.gender)} />
                    ) : null}
                    <Row
                      label={t("CRM listing")}
                      value={
                        listing.crm.listing_code
                          ? t("Code {code}", { code: listing.crm.listing_code })
                          : listing.crm.existing_listing_code
                            ? t("Will update {code}", { code: listing.crm.existing_listing_code })
                            : null
                      }
                    />
                    <Row label={t("Photos uploaded")} value={listing.crm.listing_code ? listing.crm.photos_uploaded : null} />
                    <Row label={t("Status in CRM")} value="Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)" />
                    <Row
                      label={t("Remarks (Στοιχεία Ανάθεσης)")}
                      value={[formatDate(listing.created_at), listing.source_url, ...(listing.other_urls || [])].filter(Boolean).join(" · ")}
                    />
                  </Tabs.Panel>

                  {devMode ? (
                    <Tabs.Panel id="dev" className="flex flex-col gap-3 pt-4">
                      {loadingRaw ? <Spinner /> : null}
                      {raw ? (
                        <>
                          {(raw.raw as Record<string, unknown>)?.crm_payload ? (
                            <>
                              <h4 className="font-medium">{t("CRM payload")}</h4>
                              <Json value={(raw.raw as Record<string, unknown>).crm_payload} />
                            </>
                          ) : null}
                          <h4 className="font-medium">{t("Processed listing")}</h4>
                          <Json value={{ ...raw, raw: undefined }} />
                          <h4 className="font-medium">{t("Scraped data")}</h4>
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
                  {t("Original ad")}
                </Button>
                {listing.crm.url ? (
                  <Button onPress={() => openExternal(listing.crm.url)}>
                    <ExternalLink className="size-4" />
                    {t("Open in CRM")}
                  </Button>
                ) : (
                  <Button slot="close">{t("Close")}</Button>
                )}
              </Modal.Footer>
            </>
          ) : null}
        </Modal.Dialog>
      </Modal.Container>
    </Modal.Backdrop>
  );
}
