"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BriefcaseBusiness } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { hrs } from "@/components/availability";
import type { Potential } from "@/components/staffing-interest";
import { Badge, Button, Callout, Card, Field, Input, LoadError, SectionHeader, Skeleton } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { date, dateTime } from "@/lib/format";

type Opp = {
  id: string; title: string; summary: string | null; is_member: boolean; role: string | null; skills: string[]; urgency: string;
  remaining_demand_minutes: number; status: string; interested_minutes: number | null;
  rate: string | null; currency: string | null; rate_unit: string | null; rate_indicative: boolean; rate_basis: string;
  potential_earnings: { amount: string | null; amount_max?: string | null; currency: string | null; method: string; note: string;
    expected_tasks?: { min: number; max: number } | null };
  task_minutes?: { min: number; max: number } | null;
  requirements: { code: string; message: string }[]; deadline: string; accepting_responses: boolean; can_update: boolean; can_withdraw: boolean; offer_id: string | null; version: number;
};
type Week = { week_start: string; starts_at: string; capacity: Potential; opportunities: Opp[]; potential_earnings_by_currency: Record<string, string> };
type Mine = { weeks: Week[]; notice: string; illustrative_weekly_hours: number };

const STATUS_LABEL: Record<string, string> = {
  awaiting_response: "Waiting for your answer", interested: "Interest sent", declined: "Declined", withdrawn: "Withdrawn",
  offer_issued: "Offer made: answer it above", accepted: "Accepted", expired: "Closed",
};

function CapacityLine({ c, illustrative }: { c: Potential; illustrative: number }) {
  if (c.confirmed) {
    return <p className="text-sm">You confirmed <strong>{hrs(c.declared_minutes)}</strong>: {hrs(c.committed_minutes)} committed, {hrs(c.reserved_minutes)} held for pending offers, <strong>{hrs(c.confirmed_spare_minutes)}</strong> spare.</p>;
  }
  if (c.indicative_spare_minutes != null) {
    return <p className="text-sm">About <strong>{hrs(c.indicative_spare_minutes)}</strong> spare, from your {c.indicative_basis === "profile_preference" ? "usual weekly hours" : "last confirmed week"}. <span className="text-muted">Indicative: confirm your availability to make it count.</span></p>;
  }
  return <p className="text-sm">Your availability for this week is unknown. Tell us how many hours you could work in total. <span className="text-muted">({illustrative}h is only an example, not an assumption.)</span></p>;
}

const money = (n: number) => (Math.round(n * 100) / 100).toFixed(2);

function estimate(o: Opp, hours: number) {
  if (!o.rate || o.rate_unit !== "hour" || !hours) return null;
  return money(hours * Number(o.rate));
}

/** Per-task pay: the hours become a range of tasks (slowest to fastest expected pace), times the per-task rate. Mirrors
 * the server's estimate (whole tasks only). */
function taskEstimate(o: Opp, hours: number) {
  const tm = o.task_minutes;
  if (!o.rate || o.rate_unit !== "task" || !tm || !hours) return null;
  const minutes = Math.round(hours * 60);
  const lo = Math.floor(minutes / tm.max), hi = Math.floor(minutes / tm.min);
  return { lo, hi, low: money(lo * Number(o.rate)), high: money(hi * Number(o.rate)) };
}

const span = (a: string | number, b: string | number) => (a === b ? `${a}` : `${a}–${b}`);

function OppRow({ o, week, illustrative }: { o: Opp; week: Week; illustrative: number }) {
  const qc = useQueryClient();
  const [hours, setHours] = useState(o.interested_minutes != null ? String(o.interested_minutes / 60) : "");
  const [total, setTotal] = useState("");
  const respond = useMutation({
    mutationFn: (action: "interested" | "declined" | "withdrawn") => post(`/me/staffing-opportunities/${o.id}/respond`, {
      action, ...(action === "interested" ? { hours: Number(hours), ...(total ? { total_hours: Number(total) } : {}) } : {}),
      // The terms on screen: a first answer is refused if they changed meanwhile, so what's saved is what was shown.
      shown_terms: { rate: o.rate, currency: o.currency, rate_unit: o.rate_unit, rate_basis: o.rate_basis, task_minutes: o.task_minutes },
      // The offer on screen: a withdrawal is refused if another one is linked now, so it never declines an unseen offer.
      shown_offer_id: o.offer_id, shown_version: o.version }),
    onSuccess: (_, action) => {
      qc.invalidateQueries({ queryKey: ["my-opportunities"] });
      qc.invalidateQueries({ queryKey: ["availability-next"] });
      qc.invalidateQueries({ queryKey: ["staffing-offers"] });
      toast.success(action === "interested" ? "Interest sent. Nothing is committed until you accept an offer." : action === "declined" ? "Declined" : "Interest withdrawn");
    },
    onError: (e) => {
      if (e instanceof ApiError && (e.code === "terms_changed" || e.code === "offer_changed")) void qc.invalidateQueries({ queryKey: ["my-opportunities"] });
      toast.error(e instanceof ApiError && e.blockedBy.length ? `${e.message}: ${e.blockedBy[0]!.message}` : (e as Error).message);
    },
  });
  const est = estimate(o, Number(hours));
  const tEst = taskEstimate(o, Number(hours));
  const editable = o.can_update && o.status !== "offer_issued";
  return (
    <li className="space-y-2 rounded-lg border border-border p-3" data-testid="opportunity">
      <div className="flex flex-wrap items-center gap-2">
        <p className="font-medium">{o.title}</p>
        {o.urgency === "urgent" && <Badge tone="danger">Urgent</Badge>}
        <Badge tone={o.status === "interested" || o.status === "accepted" ? "success" : o.status === "awaiting_response" ? "info" : "neutral"}>{STATUS_LABEL[o.status] ?? o.status}</Badge>
      </div>
      {o.summary && <p className="text-sm text-muted">{o.summary}</p>}
      <dl className="grid grid-cols-2 gap-x-4 gap-y-1 text-xs sm:grid-cols-3">
        {o.role && <div><dt className="text-muted">Role</dt><dd>{o.role}</dd></div>}
        {o.skills.length > 0 && <div><dt className="text-muted">Skills</dt><dd>{o.skills.join(", ")}</dd></div>}
        <div><dt className="text-muted">Still needed</dt><dd className="tnum">{hrs(o.remaining_demand_minutes)}</dd></div>
        <div><dt className="text-muted">Rate</dt><dd className="tnum">{o.rate ? `${o.currency} ${o.rate} per ${o.rate_unit}` : "Confirmed in any offer"}{o.rate && o.rate_indicative && " (indicative)"}</dd></div>
        <div><dt className="text-muted">Respond by</dt><dd>{dateTime(o.deadline)}</dd></div>
        {o.task_minutes && <div><dt className="text-muted">Time per task</dt><dd className="tnum">{span(o.task_minutes.min, o.task_minutes.max)} min</dd></div>}
        {o.potential_earnings.amount && <div><dt className="text-muted">Potential gross</dt><dd className="tnum">{o.potential_earnings.currency} {span(o.potential_earnings.amount, o.potential_earnings.amount_max ?? o.potential_earnings.amount)}</dd></div>}
      </dl>
      {o.requirements.length > 0 && <p className="text-xs text-muted">Before any offer: {o.requirements.map((r) => r.message).join(" · ")}</p>}
      {editable && (
        <div className="flex flex-wrap items-end gap-2">
          <Field label="Extra hours you could do" htmlFor={`h-${o.id}`}><Input id={`h-${o.id}`} type="number" min={0.5} max={80} step={0.5} className="w-28" value={hours} onChange={(e) => setHours(e.target.value)} /></Field>
          {!week.capacity.confirmed && (
            <Field label="Your total hours that week" htmlFor={`t-${o.id}`} hint="Optional: confirms your availability">
              <Input id={`t-${o.id}`} type="number" min={0} max={80} step={0.5} className="w-28" value={total} onChange={(e) => setTotal(e.target.value)} placeholder={`e.g. ${illustrative}`} />
            </Field>
          )}
          <Button size="sm" disabled={!hours || Number(hours) <= 0} loading={respond.isPending && respond.variables === "interested"} onClick={() => respond.mutate("interested")}>
            {o.status === "interested" ? "Update" : "I'm interested"}
          </Button>
          {o.status !== "declined" && <Button size="sm" variant="ghost" loading={respond.isPending && respond.variables === "declined"} onClick={() => respond.mutate("declined")}>Not this week</Button>}
        </div>
      )}
      {est && editable && <p className="text-xs text-muted">{hours}h × {o.currency} {o.rate} = <span className="tnum font-medium text-foreground">{o.currency} {est}</span> potential gross{o.rate_indicative ? " at an indicative rate" : ""}. Not guaranteed.</p>}
      {tEst && editable && <p className="text-xs text-muted" data-testid="task-estimate">{hours}h at {span(o.task_minutes!.min, o.task_minutes!.max)} min a task ≈ {span(tEst.lo, tEst.hi)} tasks × {o.currency} {o.rate} = <span className="tnum font-medium text-foreground">{o.currency} {span(tEst.low, tEst.high)}</span> potential gross. An estimate: you&apos;re paid per accepted task. Not guaranteed.</p>}
      {o.rate_unit === "task" && !o.task_minutes && <p className="text-xs text-muted">Paid per task, so there&apos;s no hourly estimate.</p>}
      {o.rate_unit === "fixed" && <p className="text-xs text-muted">A fixed fee, so there&apos;s no hourly estimate.</p>}
      {o.can_withdraw && <Button size="sm" variant="ghost" loading={respond.isPending && respond.variables === "withdrawn"} onClick={() => respond.mutate("withdrawn")}>Withdraw interest</Button>}
    </li>
  );
}

/** "Additional work opportunities": staffing requests ops asked this expert about. Interest is never a commitment. */
export function AdditionalWork() {
  const q = useQuery({ queryKey: ["my-opportunities"], queryFn: () => api<Mine>("/me/staffing-opportunities"), refetchInterval: 30000 });
  return (
    <Card className="space-y-3" data-testid="additional-work">
      <SectionHeader icon={BriefcaseBusiness} title="Additional work opportunities" description="Teams that need extra hours and asked whether you're interested." />
      {q.isLoading ? <Skeleton className="h-24" /> : q.isError ? <LoadError what="your opportunities" onRetry={() => q.refetch()} /> : !q.data?.weeks.length ? (
        <p className="text-sm text-muted">No requests right now. When a team needs extra hours and you&apos;re a good fit, it appears here.</p>
      ) : (
        <>
          <Callout tone="neutral" className="text-xs">{q.data.notice}</Callout>
          {q.data.weeks.map((w) => (
            <section key={w.week_start} className="space-y-2" aria-label={`Week of ${date(w.week_start)}`}>
              <h3 className="text-sm font-semibold">Week of {date(w.week_start)}</h3>
              <CapacityLine c={w.capacity} illustrative={q.data!.illustrative_weekly_hours} />
              <ul className="space-y-2">{w.opportunities.map((o) => <OppRow key={o.id} o={o} week={w} illustrative={q.data!.illustrative_weekly_hours} />)}</ul>
              {Object.keys(w.potential_earnings_by_currency).length > 0 && (
                <p className="text-xs text-muted">Potential gross if every interest became an accepted offer: {Object.entries(w.potential_earnings_by_currency).map(([c, a]) => <Badge key={c} className="ml-1">{c} {a}</Badge>)}</p>
              )}
            </section>
          ))}
        </>
      )}
    </Card>
  );
}
