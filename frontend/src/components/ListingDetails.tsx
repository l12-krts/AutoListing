import { Badge, Button, CopyButton, Dialog, Modal, Spinner, Tab, TabList, TabPanel, Tabs } from "krts.ui";
import { ExternalLink } from "lucide-react";
import { useEffect, useState } from "react";
import { api } from "../lib/api";
import { formatDate, formatNumber, formatPhone, formatPrice, formatSize, openExternal, salutation } from "../lib/format";
import { useT } from "../lib/i18n";
import type { Listing } from "../lib/types";
import { useApp } from "./AppContext";
import { StatusChip } from "./ListingCard";

function Row({ label, value }: { label: string; value?: string | number | null }) {
  if (value === null || value === undefined || value === "") return null;
  return (
    <div className="flex justify-between gap-4 border-b border-line-subtle py-2 text-sm last:border-0">
      <span className="text-fg-muted">{label}</span>
      <span className="text-right font-medium break-words">{value}</span>
    </div>
  );
}

function Json({ value }: { value: unknown }) {
  const { t } = useT();
  const text = JSON.stringify(value, null, 2);
  return (
    <div className="relative">
      <CopyButton value={text} size="xs" variant="secondary" label={t("Copy")} copiedLabel={t("Copied")} className="absolute top-2 right-2" />
      <pre className="max-h-[50vh] overflow-auto rounded-[10px] bg-surface p-3 font-mono text-xs">{text}</pre>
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
  // Keep the last listing while the dialog animates out.
  const [shown, setShown] = useState<Listing | null>(listing);
  useEffect(() => {
    if (listing) setShown(listing);
  }, [listing]);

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

  const l = shown;
  const features = Object.entries(l?.features || {})
    .filter(([, on]) => on)
    .map(([key]) => meta?.feature_labels?.[key] || key);

  return (
    <Modal isOpen={!!listing} onOpenChange={(open) => !open && onClose()} size="lg" className="max-w-3xl">
      {l ? (
        <Dialog
          className="max-h-[88vh]"
          title={`${l.property_type_label || t("Listing")} · ${formatSize(l.size_sqm)} · ${formatPrice(l.price)}`}
          footer={(close) => (
            <>
              <Button size="sm" variant="secondary" onPress={() => openExternal(l.source_url)} startContent={<ExternalLink className="size-4" />}>
                {t("Original ad")}
              </Button>
              {l.crm.url ? (
                <Button size="sm" variant="primary" onPress={() => openExternal(l.crm.url)} startContent={<ExternalLink className="size-4" />}>
                  {t("Open in CRM")}
                </Button>
              ) : (
                <Button size="sm" variant="primary" onPress={close}>
                  {t("Close")}
                </Button>
              )}
            </>
          )}
        >
          <div className="-mt-2 flex flex-wrap items-center gap-2">
            <StatusChip listing={l} />
            <Badge>{l.source_label}</Badge>
            {tx(l.status_reason) ? <span className="text-sm text-fg-muted">{tx(l.status_reason)}</span> : null}
          </div>
          <Tabs onSelectionChange={(key) => key === "dev" && loadRaw()} className="min-h-0 flex-1">
            <TabList aria-label={t("Listing details")} variant="underline">
              <Tab id="overview">{t("Overview")}</Tab>
              <Tab id="owner">{t("Owner & CRM")}</Tab>
              {devMode ? <Tab id="dev">{t("Raw data")}</Tab> : null}
            </TabList>

            <TabPanel id="overview" className="flex min-h-0 flex-col gap-4 overflow-y-auto pr-1">
              {l.images.length > 0 ? (
                <div className="flex gap-2 overflow-x-auto pb-1">
                  {l.images.slice(0, 12).map((src) => (
                    <img
                      key={src}
                      src={src}
                      alt=""
                      className="h-28 w-40 shrink-0 rounded-[10px] object-cover"
                      loading="lazy"
                      referrerPolicy="no-referrer"
                    />
                  ))}
                </div>
              ) : null}
              <div className="grid gap-x-8 sm:grid-cols-2">
                <div>
                  <Row label={t("Purpose")} value={l.transaction === "sale" ? t("Sale") : t("Rent")} />
                  <Row label={t("Area")} value={[l.location.subarea, l.location.area].filter(Boolean).join(", ")} />
                  <Row label={t("Address")} value={l.location.street ? `${l.location.street} ${l.location.street_no || ""}`.trim() : null} />
                  <Row label={t("Postcode")} value={l.location.zipcode} />
                  <Row label={t("Size")} value={formatSize(l.size_sqm)} />
                  <Row label={t("Price")} value={formatPrice(l.price)} />
                  <Row label={t("Price / m²")} value={l.price && l.size_sqm ? formatPrice(Math.round(l.price / l.size_sqm)) : null} />
                  <Row label={t("Plot")} value={l.plot_area ? formatSize(l.plot_area) : null} />
                  <Row label={t("Ad created")} value={formatDate(l.created_at)} />
                </div>
                <div>
                  <Row label={t("Bedrooms")} value={l.bedrooms} />
                  <Row label={t("Bathrooms")} value={l.bathrooms} />
                  <Row label={t("WC")} value={l.wc} />
                  <Row label={t("Kitchens")} value={l.kitchens} />
                  <Row label={t("Living rooms")} value={l.living_rooms} />
                  <Row label={t("Floor")} value={l.floor} />
                  <Row label={t("Levels")} value={l.levels} />
                  <Row label={t("Built")} value={l.under_construction ? t("Under construction") : l.year_built} />
                  <Row label={t("Renovated")} value={l.renovation_year} />
                  <Row label={t("Condition")} value={l.condition} />
                  <Row label={t("Energy class")} value={l.energy_class} />
                  <Row label={t("Heating")} value={[l.heating_type, l.heating_medium].filter(Boolean).join(" · ")} />
                  <Row label={t("Parking")} value={l.parking} />
                  <Row label={t("Furnished")} value={l.furnished} />
                  <Row label={t("Monthly fees")} value={l.monthly_fees ? `${formatNumber(l.monthly_fees)} €` : null} />
                </div>
              </div>
              {features.length > 0 ? (
                <div className="flex flex-wrap gap-1.5">
                  {features.map((f) => (
                    <Badge key={f}>{f}</Badge>
                  ))}
                </div>
              ) : null}
              {l.description ? (
                <p className="text-sm leading-relaxed whitespace-pre-line">{l.description}</p>
              ) : (
                <p className="text-sm text-fg-muted">{t("The ad has no description.")}</p>
              )}
              {l.warnings.length > 0 ? (
                <ul className="list-disc pl-5 text-sm text-warning">
                  {l.warnings.map((w) => (
                    <li key={tx(w)}>{tx(w)}</li>
                  ))}
                </ul>
              ) : null}
            </TabPanel>

            <TabPanel id="owner" className="flex min-h-0 flex-col overflow-y-auto pr-1">
              <Row label={t("Owner")} value={l.owner.name || t("Private owner (name not published)")} />
              <Row label={t("Phone")} value={formatPhone(l.owner.phone) || t("Not published")} />
              <Row label={t("E-mail")} value={l.owner.email} />
              <Row label={t("CRM location")} value={l.crm.location_label} />
              <Row
                label={t("CRM contact")}
                value={
                  l.crm.customer_id
                    ? `#${l.crm.customer_id} ${l.crm.customer_created ? t("(new)") : t("(existing)")}`
                    : l.crm.existing_customer_id
                      ? t("Already in CRM: {name} #{id}", {
                          name: l.crm.existing_customer_name || "",
                          id: l.crm.existing_customer_id,
                        })
                      : l.crm.new_contact_name
                        ? t("Will be created as {name}", { name: l.crm.new_contact_name })
                        : t("Will be created")
                }
              />
              {!l.crm.existing_customer_id && !l.crm.customer_id && l.crm.new_contact_name ? (
                <Row label={t("Salutation")} value={salutation(l.owner.gender)} />
              ) : null}
              <Row
                label={t("CRM listing")}
                value={
                  l.crm.listing_code
                    ? t("Code {code}", { code: l.crm.listing_code })
                    : l.crm.existing_listing_code
                      ? t("Will update {code}", { code: l.crm.existing_listing_code })
                      : null
                }
              />
              <Row label={t("Photos uploaded")} value={l.crm.listing_code ? l.crm.photos_uploaded : null} />
              <Row label={t("Status in CRM")} value="Ιδιωτικό-Εμπιστευτικό (Διαθέσιμο)" />
              <Row
                label={t("Remarks (Στοιχεία Ανάθεσης)")}
                value={[formatDate(l.created_at), l.source_url, ...(l.other_urls || [])].filter(Boolean).join(" · ")}
              />
            </TabPanel>

            {devMode ? (
              <TabPanel id="dev" className="flex min-h-0 flex-col gap-3 overflow-y-auto pr-1">
                {loadingRaw ? <Spinner size={18} /> : null}
                {raw ? (
                  <>
                    {(raw.raw as Record<string, unknown>)?.crm_payload ? (
                      <>
                        <h4 className="text-sm font-medium">{t("CRM payload")}</h4>
                        <Json value={(raw.raw as Record<string, unknown>).crm_payload} />
                      </>
                    ) : null}
                    <h4 className="text-sm font-medium">{t("Processed listing")}</h4>
                    <Json value={{ ...raw, raw: undefined }} />
                    <h4 className="text-sm font-medium">{t("Scraped data")}</h4>
                    <Json value={raw.raw} />
                  </>
                ) : null}
              </TabPanel>
            ) : null}
          </Tabs>
        </Dialog>
      ) : null}
    </Modal>
  );
}
