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

export async function api<T = unknown>(path: string, opts: Options = {}): Promise<T> {
  const headers: Record<string, string> = { ...opts.headers, "X-Requested-With": "fetch" };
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
  if (res.status === 204) return undefined as T;
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    const e = data?.error ?? {};
    throw new ApiError(res.status, e.code ?? "error", e.message ?? `Request failed (${res.status})`, e.blocked_by ?? [], e.findings ?? []);
  }
  return data as T;
}

export const post = <T = unknown>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
export const put = <T = unknown>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
