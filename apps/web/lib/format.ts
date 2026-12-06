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
