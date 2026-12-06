export function money(min: string | null, max: string | null, currency: string, unit: string) {
  const f = (v: string) => new Intl.NumberFormat("en", { style: "currency", currency, maximumFractionDigits: 0 }).format(Number(v));
  if (min && max && min !== max) return `${f(min)}–${f(max)} / ${unit}`;
  if (min || max) return `${f((min ?? max)!)} / ${unit}`;
  return "Rate on request";
}

export function date(iso: string | null | undefined) {
  if (!iso) return "—";
  return new Date(iso).toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
}

export function dateTime(iso: string | null | undefined) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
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
