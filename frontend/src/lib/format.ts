const euro = new Intl.NumberFormat("el-GR", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });
const number = new Intl.NumberFormat("el-GR", { maximumFractionDigits: 1 });

export const formatPrice = (value?: number | null) => (value ? euro.format(value) : "—");
export const formatSize = (value?: number | null) => (value ? `${number.format(value)} m²` : "—");
export const formatNumber = (value?: number | null) => (value || value === 0 ? number.format(value) : "—");

/** "2026-10-09" → "09/10/2026" (the date format used in the CRM remarks). */
export function formatDate(iso?: string | null): string {
  const m = iso?.match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${m[3]}/${m[2]}/${m[1]}` : "";
}

export function formatPhone(phone?: string | null): string {
  if (!phone) return "";
  if (/^\d{10}$/.test(phone)) return `${phone.slice(0, 3)} ${phone.slice(3, 6)} ${phone.slice(6)}`;
  return phone;
}

export function elapsed(from?: string, to?: string): string {
  if (!from) return "";
  const ms = (to ? new Date(to).getTime() : Date.now()) - new Date(from).getTime();
  const s = Math.max(0, Math.round(ms / 1000));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}

export function copyText(text: string): Promise<void> {
  if (navigator.clipboard?.writeText) return navigator.clipboard.writeText(text);
  const area = document.createElement("textarea");
  area.value = text;
  document.body.appendChild(area);
  area.select();
  document.execCommand("copy");
  area.remove();
  return Promise.resolve();
}

export function openExternal(url?: string | null) {
  if (!url) return;
  const bridge = (window as unknown as { autolisting?: { openExternal?: (u: string) => void } }).autolisting;
  if (bridge?.openExternal) bridge.openExternal(url);
  else window.open(url, "_blank", "noopener,noreferrer");
}

/** The CRM's Προσφώνηση for a contact of this gender (CRM values, the same in both languages). */
export function salutation(gender?: "male" | "female" | null): string {
  return gender === "male" ? "Κύριε" : gender === "female" ? "Κυρία" : "Άνευ";
}

/** A pasted link whose ad could not be read (manual upload): it has only its link and the reason. */
export const isUnreadAd = (listing: { property_type_label: string }) => !listing.property_type_label;

/** "Διαμέρισμα, 78 m² · Αγία Άννα, Χαλάνδρι", or the ad's link when it could not be read. */
export function listingName(l: {
  property_type_label: string;
  size_sqm?: number | null;
  source_url: string;
  location: { area?: string | null; subarea?: string | null };
}): string {
  if (isUnreadAd(l)) return l.source_url;
  const place = [l.location.subarea, l.location.area].filter(Boolean).join(", ");
  return [[l.property_type_label, l.size_sqm ? `${l.size_sqm} m²` : ""].filter(Boolean).join(", "), place]
    .filter(Boolean)
    .join(" · ");
}
