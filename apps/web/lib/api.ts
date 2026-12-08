// Thin typed fetch wrapper. All calls are same-origin (/api/*), proxied to FastAPI by Next.

export type Blocker = { code: string; message: string; overridable?: boolean };
// A structured finding from the backend compliance policy service.
export type Finding = {
  code: string; policy_id: string; policy_version: string; severity: "warning" | "human_review" | "blocked";
  field: string | null; explanation: string; resolution: string; refs?: string[] | null;
};

export class ApiError extends Error {
  constructor(public status: number, public code: string, message: string, public blockedBy: Blocker[] = [], public findings: Finding[] = []) {
    super(message);
  }
}

/** Findings for one field (e.g. "answers.q1" or "declarations.<key>"), to show next to that input. */
export function findingsFor(error: unknown, field: string): Finding[] {
  return error instanceof ApiError ? error.findings.filter((f) => f.field === field) : [];
}

type Options = { method?: string; body?: unknown; form?: FormData; signal?: AbortSignal; headers?: Record<string, string> };

// --- Project scope (ops) --------------------------------------------------------------------------------------------
// The project selected in the ops switcher. It is sent as X-Project-Scope on ops calls; the API validates it against the
// user's assignments on every request, so it only ever narrows what the server returns (it is never the access control).
let projectScope: string | null = null;
let scopeEpoch = 0;
export const SCOPE_HEADER = "X-Project-Scope";
export const getProjectScope = () => projectScope;
export const getScopeEpoch = () => scopeEpoch;
/** Change the scope. Bumps the epoch, so a response to a request sent under the previous scope is dropped. */
export function setProjectScope(value: string | null) {
  if (value === projectScope) return;
  projectScope = value;
  scopeEpoch += 1;
}
export class StaleScopeError extends Error {
  constructor() { super("The project changed while this was loading"); this.name = "StaleScopeError"; }
}
const scoped = (path: string) => path.startsWith("/ops/") || path === "/ops" || path.startsWith("/me/notifications");

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { ...opts.headers, "X-Requested-With": "fetch" };
  const epoch = scopeEpoch;
  if (projectScope && scoped(path)) headers[SCOPE_HEADER] = projectScope;
  let body: BodyInit | undefined;
  if (opts.form) body = opts.form;
  else if (opts.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(opts.body);
  }
  const res = await fetch(`/api/v1${path}`, {
    method: opts.method ?? (body ? "POST" : "GET"),
    headers,
    body,
    credentials: "same-origin",
    signal: opts.signal,
  });
  // Sent under another project: never show it (or let it update the cache) after the switch.
  if (scoped(path) && epoch !== scopeEpoch) throw new StaleScopeError();
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  // Again after reading the body: the switch may have happened while it was arriving.
  if (scoped(path) && epoch !== scopeEpoch) throw new StaleScopeError();
  if (!res.ok) {
    const e = data?.error ?? {};
    if (e.code === "project_scope_forbidden" && typeof window !== "undefined") {
      window.dispatchEvent(new CustomEvent("aptura:scope-forbidden"));  // access lost: the switcher moves on
    }
    throw new ApiError(res.status, e.code ?? "error", e.message ?? `Request failed (${res.status})`, e.blocked_by ?? [], e.findings ?? []);
  }
  return data as T;
}

export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
export const put = <T = unknown>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
