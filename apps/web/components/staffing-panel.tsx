"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Breakdown, hrs, SourceBadge, type Capacity } from "@/components/availability";
import { InterestPanel } from "@/components/staffing-interest";
import { Badge, Button, Card, Empty, Field, Input, SectionHeader, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { ApiError, api, post, type Finding } from "@/lib/api";

type Req = {
  id: string; week_start: string; mode: "incremental" | "target"; required_minutes: number; project_allocated_minutes: number;
  accepted_minutes: number; pending_minutes: number; remaining_minutes: number; skills: string[]; urgency: string; role: string | null;
  notes: string; status: string;
  required_tasks?: number | null; remaining_tasks?: { min: number; max: number } | null;
  interest?: { asked: number; interested: number; interested_minutes: number; declined: number; awaiting: number };
  opportunity_title?: string | null;
};
type Cand = { expert_id: string; name: string; membership_id?: string; capacity: Capacity; matched_skills: string[]; offerable?: boolean };
type Detail = Req & { team: Cand[]; pool: Cand[]; offers: { id: string; name: string; minutes: number; status: string; expires_at: string }[] };

function nextSaturday() {
  const d = new Date();
  d.setUTCDate(d.getUTCDate() + ((6 - d.getUTCDay() + 7) % 7 || 7));
  return d.toISOString().slice(0, 10);
}
function err(e: unknown) {
  if (e instanceof ApiError && e.blockedBy.length) toast.error(e.message, { description: e.blockedBy.map((b) => `• ${b.message}`).join("\n") });
  else toast.error((e as Error).message);
}

type TaskMinutes = { min: number; max: number } | null;

export function StaffingPanel({ projectId, taskMinutes = null }: { projectId: string; taskMinutes?: TaskMinutes }) {
  const qc = useQueryClient();
  const list = useQuery({ queryKey: ["staffing", projectId], queryFn: () => api<Req[]>(`/ops/projects/${projectId}/staffing-requests`) });
  const [open, setOpen] = useState<string | null>(null);
  const [form, setForm] = useState({ week_start: nextSaturday(), mode: "incremental", hours: "8", tasks: "100", skills: "", urgency: "normal", role: "", notes: "" });
  // What experts outside the project are told (never the project or client), and an indicative rate for them.
  const [opp, setOpp] = useState({ title: "", summary: "", rate: "", currency: "USD", unit: taskMinutes ? "task" : "hour", deadline: "" });
  // Task-based projects can give demand in tasks: the server plans it at the slowest expected pace.
  const [inTasks, setInTasks] = useState(!!taskMinutes);
  const byTasks = !!taskMinutes && inTasks;
  const create = useMutation({
    mutationFn: () => post<Req>(`/ops/projects/${projectId}/staffing-requests`, {
      week_start: form.week_start, mode: form.mode, urgency: form.urgency, notes: form.notes,
      ...(byTasks ? { tasks: Number(form.tasks) } : { hours: Number(form.hours) }), role: form.role || null, skills: form.skills.split(",").map((s) => s.trim()).filter(Boolean),
      opportunity_title: opp.title || null, opportunity_summary: opp.summary || null,
      ...(opp.rate ? { advertised_rate: Number(opp.rate), advertised_currency: opp.currency, rate_unit: opp.unit } : {}),
      ...(opp.deadline ? { response_deadline: new Date(opp.deadline).toISOString() } : {}),
    }),
    onSuccess: (r) => { qc.invalidateQueries({ queryKey: ["staffing", projectId] }); setOpen(r.id); toast.success("Staffing request created"); },
    onError: err,
  });
  return (
    <div className="grid gap-6 lg:grid-cols-[320px_minmax(0,1fr)]">
      <Card className="h-fit space-y-3">
        <SectionHeader title="New staffing request" description="See team and pool capacity for one week." />
        <Field label="Week starting (Saturday)" htmlFor="sw"><Input id="sw" type="date" value={form.week_start} onChange={(e) => setForm({ ...form, week_start: e.target.value })} /></Field>
        <Field label="Request type" htmlFor="sm" hint={form.mode === "incremental" ? "Extra hours on top of current commitments" : "Total project hours for the week; existing commitments count toward it"}>
          <Select id="sm" value={form.mode} onChange={(e) => setForm({ ...form, mode: e.target.value })}><option value="incremental">Additional hours</option><option value="target">Target total</option></Select>
        </Field>
        {taskMinutes && (
          <Field label="Demand in" htmlFor="sunit" hint={`Tasks take ${taskMinutes.min}–${taskMinutes.max} min; hours are planned at ${taskMinutes.max} min a task`}>
            <Select id="sunit" value={inTasks ? "tasks" : "hours"} onChange={(e) => setInTasks(e.target.value === "tasks")}><option value="tasks">Tasks</option><option value="hours">Hours</option></Select>
          </Field>
        )}
        {byTasks
          ? <Field label="Tasks" htmlFor="st" hint={`≈ ${hrs(Number(form.tasks || 0) * taskMinutes!.max)} at the slowest pace`}><Input id="st" type="number" min={1} value={form.tasks} onChange={(e) => setForm({ ...form, tasks: e.target.value })} /></Field>
          : <Field label="Hours" htmlFor="sh"><Input id="sh" type="number" min={1} value={form.hours} onChange={(e) => setForm({ ...form, hours: e.target.value })} /></Field>}
        <Field label="Skills (comma separated)" htmlFor="ss"><Input id="ss" value={form.skills} onChange={(e) => setForm({ ...form, skills: e.target.value })} /></Field>
        <Field label="Urgency" htmlFor="su"><Select id="su" value={form.urgency} onChange={(e) => setForm({ ...form, urgency: e.target.value })}><option value="normal">Normal</option><option value="urgent">Urgent</option></Select></Field>
        <Field label="Role (optional)" htmlFor="sr"><Input id="sr" value={form.role} onChange={(e) => setForm({ ...form, role: e.target.value })} /></Field>
        <Field label="Notes" htmlFor="sn"><Textarea id="sn" rows={2} value={form.notes} onChange={(e) => setForm({ ...form, notes: e.target.value })} /></Field>
        <details className="text-sm">
          <summary className="cursor-pointer text-primary">Opportunity for experts outside the project</summary>
          <div className="mt-2 space-y-2">
            <Field label="Opportunity title" htmlFor="ot" hint="Shown instead of the project name"><Input id="ot" value={opp.title} onChange={(e) => setOpp({ ...opp, title: e.target.value })} placeholder="Python evaluation work" /></Field>
            <Field label="Summary" htmlFor="os"><Textarea id="os" rows={2} value={opp.summary} onChange={(e) => setOpp({ ...opp, summary: e.target.value })} /></Field>
            <div className="grid grid-cols-3 gap-2">
              <Field label="Indicative rate" htmlFor="or"><Input id="or" type="number" min={0} value={opp.rate} onChange={(e) => setOpp({ ...opp, rate: e.target.value })} /></Field>
              <Field label="Currency" htmlFor="oc"><Input id="oc" maxLength={3} value={opp.currency} onChange={(e) => setOpp({ ...opp, currency: e.target.value.toUpperCase() })} /></Field>
              <Field label="Per" htmlFor="ou"><Select id="ou" value={opp.unit} onChange={(e) => setOpp({ ...opp, unit: e.target.value })}><option value="hour">hour</option><option value="task">task</option><option value="fixed">fixed</option></Select></Field>
            </div>
            <Field label="Respond by" htmlFor="od" hint="Before the week starts; default is the week start"><Input id="od" type="datetime-local" value={opp.deadline} onChange={(e) => setOpp({ ...opp, deadline: e.target.value })} /></Field>
          </div>
        </details>
        <Button className="w-full" loading={create.isPending} onClick={() => create.mutate()} data-testid="staffing-create">Create request</Button>
      </Card>
      <div className="space-y-3">
        {list.isLoading ? <Spinner /> : !list.data?.length ? <Empty title="No staffing requests">Create one to see team and pool capacity for a week.</Empty> :
          list.data.map((r) => (
            <Card key={r.id} className="space-y-2">
              <button className="flex w-full flex-wrap items-center gap-2 text-left" onClick={() => setOpen(open === r.id ? null : r.id)}>
                <span className="font-medium">Week of {r.week_start}</span>
                <Badge>{r.mode === "incremental" ? `+${hrs(r.required_minutes)}` : `target ${hrs(r.required_minutes)}`}</Badge>
                {r.required_tasks != null && <Badge tone="info">{r.required_tasks} tasks</Badge>}
                {r.urgency === "urgent" && <Badge tone="danger">Urgent</Badge>}
                <StatusBadge status={r.status} />
                {r.interest && r.interest.asked > 0 && <Badge tone="info">{r.interest.interested} interested · {hrs(r.interest.interested_minutes)}</Badge>}
                <span className="tnum ml-auto text-xs text-muted">allocated <span className="font-medium text-foreground">{hrs(r.project_allocated_minutes)}</span> · pending {hrs(r.pending_minutes)} · remaining <span className={r.remaining_minutes ? "font-medium text-warning" : ""}>{hrs(r.remaining_minutes)}</span>
                  {r.remaining_tasks && r.remaining_minutes > 0 && <> (≈ {r.remaining_tasks.min === r.remaining_tasks.max ? r.remaining_tasks.min : `${r.remaining_tasks.min}–${r.remaining_tasks.max}`} tasks)</>}</span>
              </button>
              {open === r.id && <RequestDetail id={r.id} projectId={projectId} />}
            </Card>
          ))}
      </div>
    </div>
  );
}

function RequestDetail({ id, projectId }: { id: string; projectId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["staffing-request", id], queryFn: () => api<Detail>(`/ops/staffing-requests/${id}`), refetchInterval: 5000 });
  const [hours, setHours] = useState<Record<string, string>>({});
  const refresh = () => { qc.invalidateQueries({ queryKey: ["staffing-request", id] }); qc.invalidateQueries({ queryKey: ["staffing", projectId] }); };
  // A confirmed integrity finding on record needs a person's reason before the offer goes out (policy service).
  // Per expert: the violation ids shown with the review request (the reason covers exactly these), or absent.
  const [needsReason, setNeedsReason] = useState<Record<string, string[]>>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});
  // The findings the reason attests to, shown beside it so the reviewer sees exactly what they are confirming.
  const [reviewOf, setReviewOf] = useState<Record<string, Finding[]>>({});
  const offer = useMutation({
    mutationFn: (b: { expert_id: string; hours: number; review_reason?: string; reviewed_violation_ids?: string[] }) => post(`/ops/staffing-requests/${id}/offers`, b),
    onSuccess: () => { refresh(); toast.success("Offer sent; capacity reserved until it's answered or expires"); },
    onError: (e, vars) => {
      const review = e instanceof ApiError ? e.findings?.filter((f) => f.severity === "human_review") : undefined;
      if (review?.length) {
        const refs = review.flatMap((f) => f.refs ?? []);
        // A refusal for findings the reason didn't cover clears it: ops must write (or re-confirm) a reason for these.
        if (vars.review_reason) setReasons((r) => ({ ...r, [vars.expert_id]: "" }));
        setNeedsReason((m) => ({ ...m, [vars.expert_id]: refs }));
        setReviewOf((m) => ({ ...m, [vars.expert_id]: review }));
      }
      err(e);
    },
  });
  const close = useMutation({ mutationFn: (status: string) => post(`/ops/staffing-requests/${id}/status`, { status }), onSuccess: refresh, onError: err });
  if (!q.data) return <Spinner />;
  const d = q.data;
  const isOpen = ["open", "partially_filled"].includes(d.status);
  return (
    <div className="space-y-4 border-t border-border pt-3">
      {d.notes && <p className="text-sm">{d.notes}</p>}
      {d.offers.length > 0 && <div className="text-sm"><p className="text-xs font-semibold uppercase text-muted">Offers</p>{d.offers.map((o) => <p key={o.id}>{o.name}: {hrs(o.minutes)} <StatusBadge status={o.status} /></p>)}</div>}
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Current team</p>
        {d.team.length === 0 ? <p className="text-sm text-muted">No assigned members.</p> : d.team.map((c) => (
          <div key={c.expert_id} className="mb-2 rounded-lg border border-border p-3" data-testid="staffing-team-row">
            <div className="mb-2 flex flex-wrap items-center gap-2"><span className="font-medium">{c.name}</span><SourceBadge source={c.capacity.source} />
              {c.matched_skills.map((s) => <Badge key={s} tone="info">{s}</Badge>)}</div>
            <Breakdown c={c.capacity} />
            {isOpen && reviewOf[c.expert_id] && (
              <ul className="mt-2 space-y-1 rounded-md border border-warning/40 p-2 text-xs" aria-label={`Findings to review for ${c.name}`}>
                {reviewOf[c.expert_id].map((f) => (
                  <li key={f.code}><span className="font-medium">{f.explanation}</span>{f.refs?.length ? ` (${f.refs.length} record${f.refs.length > 1 ? "s" : ""}: open the expert's integrity history before confirming)` : ""} {f.resolution}</li>
                ))}
              </ul>
            )}
            {isOpen && (
              <div className="mt-2 flex flex-wrap items-center gap-2">
                <Input type="number" min={0.5} step={0.5} className="w-24" placeholder="hours" value={hours[c.expert_id] ?? ""} onChange={(e) => setHours({ ...hours, [c.expert_id]: e.target.value })} />
                {needsReason[c.expert_id] && <Input aria-label={`Review reason for ${c.name}`} className="min-w-56 flex-1" placeholder="Reason to proceed (10+ characters)" value={reasons[c.expert_id] ?? ""} onChange={(e) => setReasons({ ...reasons, [c.expert_id]: e.target.value })} />}
                <Button size="sm" disabled={!hours[c.expert_id] || (needsReason[c.expert_id] && (reasons[c.expert_id] ?? "").trim().length < 10)} loading={offer.isPending}
                  onClick={() => offer.mutate({ expert_id: c.expert_id, hours: Number(hours[c.expert_id]), ...(needsReason[c.expert_id] ? { review_reason: reasons[c.expert_id], reviewed_violation_ids: needsReason[c.expert_id] } : {}) })}>Offer extra hours</Button>
                {!c.offerable && <span className="text-xs text-muted">{c.capacity.confirmed ? "No spare hours" : "Availability not confirmed: no spare assumed"}</span>}
              </div>
            )}
          </div>
        ))}
      </div>
      <div>
        <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Pool experts with confirmed spare hours</p>
        {d.pool.length === 0 ? <p className="text-sm text-muted">None for this week.</p> : (
          <ul className="divide-y divide-border rounded-lg border border-border text-sm">{d.pool.map((c) => <li key={c.expert_id} className="flex flex-wrap items-center gap-2 px-3 py-2"><span className="font-medium">{c.name}</span> <span className="tnum text-success">spare {hrs(c.capacity.spare_minutes)}</span> {c.matched_skills.map((s) => <Badge key={s} tone="info">{s}</Badge>)}</li>)}</ul>
        )}
        <p className="mt-1 text-xs text-muted">New engagements go through Ranked matches and an invitation, so vetting and contract checks still apply.</p>
      </div>
      <InterestPanel requestId={id} projectId={projectId} open={isOpen}
        onOffer={(expertId, h) => offer.mutate({ expert_id: expertId, hours: h })} />
      {isOpen && <div className="flex gap-2"><Button size="sm" variant="secondary" onClick={() => close.mutate("closed")}>Close request</Button><Button size="sm" variant="ghost" onClick={() => close.mutate("cancelled")}>Cancel</Button></div>}
    </div>
  );
}
