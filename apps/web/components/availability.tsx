"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CalendarClock, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, Input, LinkButton } from "@/components/ui";
import { api, post, put } from "@/lib/api";

export type Commitment = { project_id: string; project_name: string; recurring_minutes: number; one_off_minutes: number; total_minutes: number };
export type Capacity = {
  week_start: string; starts_at: string; ends_at: string; timezone: string; source: string; confirmed: boolean; carried: boolean;
  total_minutes: number | null; committed_minutes: number; reserved_minutes: number; spare_minutes: number | null; shortfall_minutes: number;
  confirmed_at: string | null; late: boolean; review_status: string; review_reason: string | null; commitments: Commitment[];
};
type Next = Capacity & { phase: "none" | "prompt" | "reminder" | "urgent"; deadline: string; current_week: Capacity };

export const hrs = (m: number | null | undefined) => (m == null ? "Unknown" : `${+(m / 60).toFixed(2)}h`);
const SOURCE: Record<string, string> = {
  confirmed_same: "Confirmed (same)", confirmed_increase: "Confirmed (more)", confirmed_decrease: "Confirmed (less)",
  carried_forward: "Carried forward, not confirmed", assumed_from_commitments: "Not confirmed: commitments assumed", unknown: "Unknown",
};
export const sourceLabel = (s: string) => SOURCE[s] ?? s;

function weekLabel(c: Capacity) {
  const start = new Date(c.week_start + "T12:00:00Z");
  const end = new Date(start.getTime() + 6 * 864e5);
  const f = (d: Date) => d.toLocaleDateString(undefined, { day: "numeric", month: "short", timeZone: "UTC" });
  return `Sat ${f(start)} – Fri ${f(end)}`;
}

export function Breakdown({ c }: { c: Capacity }) {
  return (
    <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-sm sm:grid-cols-5">
      <div><dt className="text-xs text-muted">Total</dt><dd className="font-medium">{hrs(c.total_minutes)}</dd></div>
      <div><dt className="text-xs text-muted">Committed</dt><dd className="font-medium">{hrs(c.committed_minutes)}</dd></div>
      <div><dt className="text-xs text-muted">Reserved (offers)</dt><dd className="font-medium">{hrs(c.reserved_minutes)}</dd></div>
      <div><dt className="text-xs text-muted">Spare</dt><dd className="font-medium">{c.spare_minutes == null ? "Unknown" : hrs(c.spare_minutes)}</dd></div>
      <div><dt className="text-xs text-muted">Shortfall</dt><dd className={c.shortfall_minutes ? "font-medium text-danger" : "font-medium"}>{hrs(c.shortfall_minutes)}</dd></div>
    </dl>
  );
}

// Demo aid: /expert?preview_phase=prompt|reminder|urgent shows that banner without changing the clock. The API
// ignores it outside local, test and demo environments.
function previewQuery(): string {
  if (typeof window === "undefined") return "";
  const p = new URLSearchParams(window.location.search).get("preview_phase");
  return p && ["prompt", "reminder", "urgent"].includes(p) ? `?preview_phase=${p}` : "";
}

export function AvailabilityCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["availability-next"], queryFn: () => api<Next>(`/me/availability/next${previewQuery()}`), refetchInterval: 30_000 });
  const [mode, setMode] = useState<null | "more" | "less">(null);
  const [hours, setHours] = useState("");
  const [editing, setEditing] = useState(false);
  // The editor is bound to the week it was opened for: if the server's "next week" rolls over while it is open,
  // the edit is dropped rather than saved against a different week.
  const [editWeek, setEditWeek] = useState<string | null>(null);
  useEffect(() => {
    if (q.data && editWeek && q.data.week_start !== editWeek) { setMode(null); setHours(""); setEditing(false); setEditWeek(null); }
    else if (q.data && !editWeek) setEditWeek(q.data.week_start);
  }, [q.data, editWeek]);
  const save = useMutation({
    mutationFn: (h: number) => put<Capacity>(`/me/availability/${editWeek ?? q.data!.week_start}`, { hours: h }),
    onSuccess: (c) => {
      qc.invalidateQueries({ queryKey: ["availability-next"] });
      setMode(null); setHours(""); setEditing(false);
      toast.success(c.review_status === "needs_review" ? "Saved. The ops team will review the reduced hours." : "Availability confirmed");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  if (!q.data) return null;
  const c = q.data;
  const committedH = c.committed_minutes / 60;
  const urgent = c.phase === "urgent";
  const prompting = !c.confirmed && c.phase !== "none";
  const deadline = new Date(c.deadline).toLocaleString(undefined, { weekday: "long", hour: "2-digit", minute: "2-digit", timeZone: c.timezone });
  const target = hours === "" ? null : mode === "more" ? committedH + Number(hours) : mode === "less" ? Math.max(0, committedH - Number(hours)) : Number(hours);

  return (
    <Card data-testid="availability-card" className={urgent && prompting ? "border-danger bg-danger-soft" : prompting ? "border-l-4 border-l-primary" : ""}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div>
          <p className="flex items-center gap-2 font-semibold">
            {urgent && prompting ? <AlertTriangle className="size-4 text-danger" /> : <CalendarClock className="size-4" />}
            {urgent && prompting ? "Confirm today: " : ""}Availability for next week
          </p>
          <p className="text-sm text-muted">{weekLabel(c)} · times in {c.timezone} · {prompting ? `confirm by ${deadline}` : sourceLabel(c.source)}</p>
        </div>
        {c.confirmed && !editing && <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>Change</Button>}
      </div>
      <div className="mt-3"><Breakdown c={c} /></div>
      {c.commitments.length > 0 && (
        <ul className="mt-2 text-xs text-muted">{c.commitments.map((x) => <li key={x.project_id}>{x.project_name}: {hrs(x.total_minutes)}{x.one_off_minutes ? ` (incl. ${hrs(x.one_off_minutes)} extra)` : ""}</li>)}</ul>
      )}
      {c.review_status === "needs_review" && <p className="mt-2 text-sm text-warning">Waiting for ops review: {c.review_reason}</p>}
      {(!c.confirmed || editing) && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            {c.committed_minutes > 0 && <Button size="sm" loading={save.isPending && mode === null} onClick={() => save.mutate(committedH)} data-testid="availability-same">Same ({hrs(c.committed_minutes)})</Button>}
            <Button size="sm" variant={mode === "more" ? "primary" : "secondary"} onClick={() => setMode("more")}>More</Button>
            {c.committed_minutes > 0 && <Button size="sm" variant={mode === "less" ? "primary" : "secondary"} onClick={() => setMode("less")}>Less</Button>}
            <Button size="sm" variant="secondary" onClick={() => { setMode(null); setHours("0"); }}>Unavailable</Button>
          </div>
          {(mode || hours === "0") && (
            <div className="flex flex-wrap items-end gap-2">
              {mode && <label className="text-sm">{mode === "more" ? (c.committed_minutes ? "Extra hours" : "Total hours") : "Fewer hours"}
                <Input type="number" min={0} max={80} step={0.5} value={hours} onChange={(e) => setHours(e.target.value)} className="mt-1 w-28" data-testid="availability-hours" />
              </label>}
              {target != null && <p className="pb-2 text-sm">New total: <span className="font-semibold">{+target.toFixed(2)}h</span>{target * 60 < c.committed_minutes && <span className="text-warning"> · below your commitments; ops will review</span>}</p>}
              <Button size="sm" disabled={target == null || target > 80} loading={save.isPending} onClick={() => save.mutate(target!)} data-testid="availability-save">Confirm</Button>
            </div>
          )}
          <p className="text-xs text-muted">Extra hours are not assigned automatically: they show as spare capacity that ops may offer you work against. If you don&apos;t answer, only your existing commitments carry forward.</p>
        </div>
      )}
    </Card>
  );
}

type Offer = { id: string; project_name: string; week_start: string; minutes: number; status: string; expires_at: string; role: string | null; notes: string };

export function StaffingOffers() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["staffing-offers"], queryFn: () => api<Offer[]>("/me/staffing-offers"), refetchInterval: 30_000 });
  const respond = useMutation({
    mutationFn: ({ id, accept }: { id: string; accept: boolean }) => post(`/me/staffing-offers/${id}/respond`, { accept }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["staffing-offers"] }); qc.invalidateQueries({ queryKey: ["availability-next"] }); toast.success("Response saved"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const open = (q.data ?? []).filter((o) => o.status === "offered");
  if (!open.length) return null;
  return (
    <Card className="space-y-3" data-testid="staffing-offers">
      <p className="font-semibold">Offers of extra hours</p>
      {open.map((o) => (
        <div key={o.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3 text-sm">
          <div><p className="font-medium">{o.project_name}: {hrs(o.minutes)} in the week of {o.week_start}</p>
            <p className="text-xs text-muted">{o.role ? `${o.role} · ` : ""}{o.notes} Expires {new Date(o.expires_at).toLocaleString()}</p></div>
          <div className="flex gap-2">
            <Button size="sm" loading={respond.isPending} onClick={() => respond.mutate({ id: o.id, accept: true })}>Accept</Button>
            <Button size="sm" variant="secondary" loading={respond.isPending} onClick={() => respond.mutate({ id: o.id, accept: false })}>Decline</Button>
          </div>
        </div>
      ))}
    </Card>
  );
}

type Refresh = { confirmed_at: string | null; due_at: string | null; due: boolean; stale: boolean; days_until_due: number | null };

export function ProfileRefreshCard() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["profile-refresh"], queryFn: () => api<Refresh>("/me/profile-refresh") });
  const confirm = useMutation({
    mutationFn: () => post<Refresh>("/me/profile-refresh/confirm"),
    onSuccess: (r) => { qc.setQueryData(["profile-refresh"], r); toast.success("Thanks, your profile is marked up to date"); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (!q.data?.due) return null;
  return (
    <Card className="flex flex-wrap items-center justify-between gap-3 border-l-4 border-l-warning" data-testid="profile-refresh">
      <div><p className="flex items-center gap-2 font-medium"><RefreshCw className="size-4" /> Is your profile still up to date? {q.data.stale && <Badge tone="warning">Overdue</Badge>}</p>
        <p className="text-sm text-muted">We ask every 90 days so ops match you to the right work.</p></div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" loading={confirm.isPending} onClick={() => confirm.mutate()}>Nothing has changed</Button>
        <LinkButton size="sm" variant="secondary" href="/expert/profile">Edit or upload a new CV</LinkButton>
      </div>
    </Card>
  );
}
