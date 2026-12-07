export function money(min: string | null, max: string | null, currency: string, unit: string) {
  const f = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency, maximumFractionDigits: 0 }).format(Number(v));
  if (min && max && min !== max) return `${f(min)}–${f(max)} / ${unit}`;
  if (min || max) return `${f((min ?? max)!)} / ${unit}`;
  return "Rate on request";
}

// The signed-in account's display time zone. Set by the workspace shell from /auth/me before any page content renders,
// so switching accounts replaces it; public pages (no account) use the browser's own zone.
let activeTimeZone: string | undefined;

function validZone(tz: string | null | undefined): string | undefined {
  if (!tz) return undefined;
  try { new Intl.DateTimeFormat(undefined, { timeZone: tz }); return tz; } catch { return undefined; }
}

/** The account's saved time zone for displayed times (Settings), or undefined for the browser's own. Operational-week
 * calculations don't use this: they stay on Europe/London on the server. A zone this browser rejects is ignored. */
export function displayTimeZone(): string | undefined {
  return activeTimeZone;
}

export function setDisplayTimeZone(tz: string | null | undefined) {
  activeTimeZone = validZone(tz);
}

const DATE_ONLY = /^\d{4}-\d{2}-\d{2}$/;

export function date(iso: string | null | undefined) {
  if (!iso) return "—";
  // A calendar date ("2026-12-07") is the same day everywhere: format it without a time-zone shift.
  if (DATE_ONLY.test(iso)) return new Date(`${iso}T00:00:00Z`).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric", timeZone: displayTimeZone() });
}

export function dateTime(iso: string | null | undefined) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit", timeZone: displayTimeZone() });
}

export function label(s: string) {
  return s.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase());
}

/** Currency amount with the currency's own symbol and two decimals; unknown codes fall back to "CODE 1.00". */
export function amount(v: string | number | null | undefined, currency: string) {
  if (v == null || v === "") return "—";
  const n = Number(v);
  try {
    return new Intl.NumberFormat("en-GB", { style: "currency", currency, minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(n);
  } catch {
    return `${currency} ${n.toFixed(2)}`;
  }
}
