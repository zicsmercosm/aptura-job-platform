// Campaign/referral codes travel with the visitor for attribution only. The server validates every code and never
// grants access because of one.
const KEY = "aptura_ref";
const VISITOR = "aptura_visitor";

export function saveRef(code: string) {
  try { sessionStorage.setItem(KEY, code); } catch {}
}
export function currentRef(): string | null {
  try { return sessionStorage.getItem(KEY); } catch { return null; }
}
export function visitorId(): string {
  try {
    let v = localStorage.getItem(VISITOR);
    if (!v) { v = crypto.randomUUID(); localStorage.setItem(VISITOR, v); }
    return v;
  } catch {
    // No storage (private mode): a per-page-load id, so unrelated browsers never share one visitor id.
    return (globalThis as { __apturaVisitor?: string }).__apturaVisitor ??= `ephemeral-${Math.random().toString(36).slice(2)}${Date.now().toString(36)}`;
  }
}
