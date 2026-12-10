const eur = new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR" });
const eur0 = new Intl.NumberFormat("en-IE", { style: "currency", currency: "EUR", maximumFractionDigits: 0 });

export const money = (v: number | string): string => eur.format(Number(v));
export const money0 = (v: number | string): string => eur0.format(Number(v));
export const hours = (h: number): string => `${h.toFixed(1)} h`;
export const pct = (v: number): string => `${Math.round(v)}%`;

export function clock(minutes: number): string {
  const m = Math.max(0, Math.round(minutes));
  return `${String(Math.floor(m / 60) % 24).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
}

export function dayLabel(iso: string): string {
  const d = new Date(`${iso}T12:00:00Z`);
  return d.toLocaleDateString("en-GB", { weekday: "short", day: "numeric", month: "short", timeZone: "UTC" });
}

/** Escape text for safe interpolation into HTML templates. */
export function esc(value: unknown): string {
  return String(value ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}
