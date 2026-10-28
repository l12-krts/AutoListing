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
