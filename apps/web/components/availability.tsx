"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CalendarClock, Clock, RefreshCw } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, Field, Input, LinkButton, SectionHeader } from "@/components/ui";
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

const SOURCE_TONE: Record<string, "success" | "warning" | "neutral" | "danger"> = {
  confirmed_same: "success", confirmed_increase: "success", confirmed_decrease: "success",
  carried_forward: "warning", assumed_from_commitments: "warning", unknown: "neutral",
};
/** Confirmed, carried-forward and unknown availability look different, so nobody mistakes an assumption for a promise. */
export function SourceBadge({ source }: { source: string }) {
  return <Badge dot tone={SOURCE_TONE[source] ?? "neutral"}>{sourceLabel(source)}</Badge>;
}

/**
 * Capacity for one week: a stacked bar (committed, reserved, spare; shortfall beyond the total) plus the exact numbers.
 * Colour is never the only signal: every segment is named with its hours below the bar.
 */
export function Breakdown({ c }: { c: Capacity }) {
  const total = c.total_minutes;
  const scale = Math.max(total ?? 0, c.committed_minutes + c.reserved_minutes, 1);
  const seg = (m: number) => `${(100 * Math.max(0, m)) / scale}%`;
  const items: { label: string; value: string; swatch: string; tone?: string }[] = [
    { label: "Total", value: hrs(total), swatch: "border border-border-strong bg-surface" },
    { label: "Committed", value: hrs(c.committed_minutes), swatch: "bg-chart-committed" },
    { label: "Reserved (offers)", value: hrs(c.reserved_minutes), swatch: "bg-chart-reserved" },
    { label: "Spare", value: c.spare_minutes == null ? "Unknown" : hrs(c.spare_minutes), swatch: "bg-chart-spare" },
    { label: "Shortfall", value: hrs(c.shortfall_minutes), swatch: "bg-chart-shortfall", tone: c.shortfall_minutes ? "text-danger" : undefined },
  ];
  return (
    <div className="space-y-3">
      <div className="relative h-2.5 w-full overflow-hidden rounded-full bg-surface-3" aria-hidden>
        {total == null ? (
          <div className="absolute inset-0 bg-[repeating-linear-gradient(135deg,var(--border-strong)_0_4px,transparent_4px_8px)] opacity-70" />
        ) : null}
        <div className="absolute inset-y-0 left-0 flex w-full">
          <div className="h-full bg-chart-committed" style={{ width: seg(c.committed_minutes) }} />
          <div className="h-full bg-chart-reserved" style={{ width: seg(c.reserved_minutes) }} />
          {c.spare_minutes != null && <div className="h-full bg-chart-spare" style={{ width: seg(c.spare_minutes) }} />}
        </div>
        {c.shortfall_minutes > 0 && <div className="absolute inset-y-0 right-0 bg-chart-shortfall" style={{ width: seg(c.shortfall_minutes) }} />}
      </div>
      <dl className="grid grid-cols-2 gap-x-4 gap-y-2 text-sm sm:grid-cols-5">
        {items.map((i) => (
          <div key={i.label}>
            <dt className="flex items-center gap-1.5 text-xs text-muted"><span className={`size-2 shrink-0 rounded-sm ${i.swatch}`} aria-hidden />{i.label}</dt>
            <dd className={`tnum mt-0.5 font-semibold ${i.tone ?? ""}`}>{i.value}</dd>
          </div>
        ))}
      </dl>
      {total == null && <p className="text-xs text-muted">Total availability is unknown for this week, so spare capacity can&apos;t be calculated.</p>}
    </div>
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
  // Increase / reduce are measured from the existing commitments, the same baseline the API uses to classify a
  // confirmation as same, increase or decrease. The API always receives the resulting weekly total.
  const baseMinutes = c.committed_minutes;
  const baseH = baseMinutes / 60;
  const absolute = mode === "more" && baseMinutes === 0;
  const amount = hours === "" ? null : Number(hours);
  const amountError = amount == null ? null
    : !Number.isFinite(amount) || amount < 0 ? "Enter a number of hours, 0 or more."
    // The API takes any number of hours and stores whole minutes, so the editor allows the same (e.g. 7.25).
    : mode === "less" && amount * 60 > baseMinutes + 1e-9 ? `You can reduce by at most ${+(Math.floor(baseMinutes / 0.6) / 100).toFixed(2)} hours (your ${baseMinutes} minutes of commitments).`
    : null;
  const target = amount == null || amountError ? null : mode === "more" ? (absolute ? amount : baseH + amount) : mode === "less" ? baseH - amount : amount;
  const overMax = target != null && target > 80;
  const targetMin = target == null ? null : Math.round(target * 60);
  const gapMin = targetMin == null ? null : targetMin - c.committed_minutes;
  // Spare capacity as the server computes it: hours held for open staffing offers are not spare.
  const spareMin = gapMin == null ? null : Math.max(0, gapMin - c.reserved_minutes);

  return (
    <Card data-testid="availability-card" className={urgent && prompting ? "border-danger-border bg-danger-soft" : prompting ? "border-primary/40 ring-1 ring-primary/15" : ""}>
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="min-w-0">
          <h2 className="flex items-center gap-2 text-[15px] font-semibold">
            {urgent && prompting ? <AlertTriangle className="size-4 text-danger" aria-hidden /> : <CalendarClock className="size-4 text-muted" aria-hidden />}
            {urgent && prompting ? "Confirm today: " : ""}Availability for next week
          </h2>
          <p className="mt-0.5 flex flex-wrap items-center gap-x-2 gap-y-1 text-[13px] text-muted">
            <span>{weekLabel(c)} · times in {c.timezone}</span>
            {prompting ? <span className="font-medium text-foreground">Confirm by {deadline}</span> : <SourceBadge source={c.source} />}
          </p>
        </div>
        {c.confirmed && !editing && <Button size="sm" variant="secondary" onClick={() => setEditing(true)}>Change</Button>}
      </div>
      <div className="mt-4"><Breakdown c={c} /></div>
      {c.commitments.length > 0 && (
        <ul className="mt-3 space-y-1 border-t border-border pt-3 text-xs text-muted">{c.commitments.map((x) => (
          <li key={x.project_id} className="flex justify-between gap-3"><span className="truncate">{x.project_name}</span><span className="tnum shrink-0 text-foreground">{hrs(x.total_minutes)}{x.one_off_minutes ? ` (incl. ${hrs(x.one_off_minutes)} extra)` : ""}</span></li>
        ))}</ul>
      )}
      {c.review_status === "needs_review" && <Callout tone="warning" className="mt-3">Waiting for ops review: {c.review_reason}</Callout>}
      {(!c.confirmed || editing) && (
        <div className="mt-4 space-y-3">
          <div className="flex flex-wrap gap-2">
            {c.committed_minutes > 0 && <Button size="sm" loading={save.isPending && mode === null} onClick={() => save.mutate(committedH)} data-testid="availability-same">Keep my commitments ({hrs(c.committed_minutes)})</Button>}
            <Button size="sm" variant={mode === "more" ? "primary" : "secondary"} aria-pressed={mode === "more"} onClick={() => { setMode("more"); setHours(""); }}>{baseMinutes ? "Increase" : "Set hours"}</Button>
            {baseMinutes > 0 && <Button size="sm" variant={mode === "less" ? "primary" : "secondary"} aria-pressed={mode === "less"} onClick={() => { setMode("less"); setHours(""); }}>Reduce</Button>}
            <Button size="sm" variant="secondary" aria-pressed={mode === null && hours === "0"} onClick={() => { setMode(null); setHours("0"); }}>Unavailable</Button>
          </div>
          {(mode || hours === "0") && (
            <div className="space-y-3 rounded-lg bg-surface-2 p-3" data-testid="availability-preview">
              {mode && (
                <Field label={absolute ? "Weekly total (hours)" : mode === "more" ? "Increase by (hours)" : "Reduce by (hours)"} htmlFor="availability-amount" error={amountError}
                  hint={absolute ? "How many hours you can work next week." : `Measured from your ${+baseH.toFixed(2)}h of commitments.`}>
                  <Input id="availability-amount" type="number" inputMode="decimal" min={0} max={80} step="any" value={hours} onChange={(e) => setHours(e.target.value)} className="w-32" data-testid="availability-hours" />
                </Field>
              )}
              {target != null && (
                <dl className="grid grid-cols-[1fr_auto] gap-x-6 gap-y-1 text-sm" aria-live="polite">
                  <dt className="text-muted">Current availability</dt><dd className="tnum text-right">{c.total_minutes == null ? "Not set" : hrs(c.total_minutes)}</dd>
                  <dt className="text-muted">Existing commitments</dt><dd className="tnum text-right">{hrs(c.committed_minutes)}</dd>
                  {mode && !absolute && <><dt className="text-muted">{mode === "more" ? "Increase by" : "Reduce by"}</dt><dd className="tnum text-right">{mode === "more" ? "+" : "−"}{+Number(hours).toFixed(2)}h</dd></>}
                  <dt className="font-medium">New availability</dt><dd className="tnum text-right font-semibold">{+target.toFixed(2)}h</dd>
                  {c.reserved_minutes > 0 && <><dt className="text-muted">Held for open offers</dt><dd className="tnum text-right">{hrs(c.reserved_minutes)}</dd></>}
                  {gapMin! >= 0
                    ? <><dt className="text-muted">Spare capacity</dt><dd className="tnum text-right text-success">{hrs(spareMin)}</dd></>
                    : <><dt className="text-muted">Shortfall</dt><dd className="tnum text-right font-medium text-danger">{hrs(-gapMin!)}</dd></>}
                </dl>
              )}
              {gapMin != null && gapMin < 0 && <Callout tone="warning">This is less than you have committed to, so the reduction will go to the operations team for review.</Callout>}
              {overMax && <p className="text-sm text-danger">The weekly maximum is 80 hours.</p>}
              <div className="flex justify-end gap-2">
                <Button size="sm" variant="ghost" onClick={() => { setMode(null); setHours(""); }}>Cancel</Button>
                <Button size="sm" disabled={target == null || overMax} loading={save.isPending} onClick={() => save.mutate(target!)} data-testid="availability-save">
                  {target == null ? "Confirm" : `Confirm ${+target.toFixed(2)}h`}
                </Button>
              </div>
            </div>
          )}
          <p className="text-xs text-muted">Extra hours are not assigned automatically: they show as spare capacity that ops may offer you work against. If you don&apos;t answer, only your existing commitments carry forward.</p>
        </div>
      )}
    </Card>
  );
}

type Declaration = { key: string; text: string };
type Offer = { id: string; project_name: string; week_start: string; minutes: number; status: string; expires_at: string;
  role: string | null; notes: string; declarations?: Declaration[] };

export function StaffingOffers() {
  const q = useQuery({ queryKey: ["staffing-offers"], queryFn: () => api<Offer[]>("/me/staffing-offers"), refetchInterval: 30_000 });
  const open = (q.data ?? []).filter((o) => o.status === "offered");
  if (!open.length) return null;
  return (
    <Card className="space-y-3 border-primary/40 ring-1 ring-primary/15" data-testid="staffing-offers">
      <SectionHeader icon={Clock} title="Offers of extra hours" description="Accepting adds the hours to your commitments for that week." />
      {open.map((o) => <OfferRow key={o.id} o={o} />)}
    </Card>
  );
}

/** One offer. A project policy that covers staffing offers asks its declarations here: Accept stays disabled until
 * each is ticked, and the ticked keys go with the acceptance. */
function OfferRow({ o }: { o: Offer }) {
  const qc = useQueryClient();
  const decls = o.declarations ?? [];
  const [ticked, setTicked] = useState<string[]>([]);
  const respond = useMutation({
    mutationFn: (accept: boolean) => post(`/me/staffing-offers/${o.id}/respond`, { accept, declarations: accept ? ticked : [] }),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["staffing-offers"] }); qc.invalidateQueries({ queryKey: ["availability-next"] });
      qc.invalidateQueries({ queryKey: ["my-opportunities"] }); toast.success("Response saved");
    },
    onError: (e) => toast.error((e as Error).message),
  });
  const missing = decls.some((d) => !ticked.includes(d.key));
  return (
    <div className="space-y-2 rounded-lg border border-border bg-surface-2/50 p-3 text-sm" data-testid="staffing-offer">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="min-w-0"><p className="font-medium">{o.project_name}: <span className="tnum">{hrs(o.minutes)}</span> in the week of {o.week_start}</p>
          <p className="mt-0.5 text-xs text-muted">{o.role ? `${o.role} · ` : ""}{o.notes} <span className="whitespace-nowrap">Expires {new Date(o.expires_at).toLocaleString(undefined, { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}</span></p></div>
        <div className="flex gap-2">
          <Button size="sm" loading={respond.isPending && respond.variables === true} disabled={missing} onClick={() => respond.mutate(true)}>Accept</Button>
          <Button size="sm" variant="secondary" loading={respond.isPending && respond.variables === false} onClick={() => respond.mutate(false)}>Decline</Button>
        </div>
      </div>
      {decls.length > 0 && (
        <fieldset className="space-y-1.5 border-t border-border pt-2" data-testid="offer-declarations">
          <legend className="text-xs font-medium text-muted">To accept, confirm the project declarations:</legend>
          {decls.map((d) => (
            <label key={d.key} className="flex items-start gap-2 text-xs">
              <input type="checkbox" className="mt-0.5" checked={ticked.includes(d.key)}
                onChange={(e) => setTicked((t) => e.target.checked ? [...t, d.key] : t.filter((k) => k !== d.key))} />
              <span>{d.text}</span>
            </label>
          ))}
        </fieldset>
      )}
    </div>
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
    <Card className="flex flex-wrap items-center justify-between gap-3 border-warning-border bg-warning-soft/40" data-testid="profile-refresh">
      <div><p className="flex items-center gap-2 font-medium"><RefreshCw className="size-4 text-warning" aria-hidden /> Is your profile still up to date? {q.data.stale && <Badge tone="warning">Overdue</Badge>}</p>
        <p className="text-sm text-muted">We ask every 90 days so ops match you to the right work.</p></div>
      <div className="flex flex-wrap gap-2">
        <Button size="sm" loading={confirm.isPending} onClick={() => confirm.mutate()}>Nothing has changed</Button>
        <LinkButton size="sm" variant="secondary" href="/expert/profile">Edit or upload a new CV</LinkButton>
      </div>
    </Card>
  );
}
