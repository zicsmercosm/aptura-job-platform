"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, Empty, ErrorBox, Input, PageHeader, SectionHeader, Select, Spinner, StatusBadge, tableClass } from "@/components/ui";
import { amount } from "@/lib/format";
import { api, post } from "@/lib/api";

type Rec = { hours_unverified?: boolean; id: string; expert_name: string; project_name: string; week_start: string; minutes: number | null; units: number | null; currency: string;
  rate: string; rate_unit: string; amount: string; status: string; payment_status: string; source: string; simulated: boolean; period: string };
type Payout = { id: string; expert_name: string; currency: string; period: string; amount: string; status: string; payment_reference: string | null };
type Fb = { id: string; expert_name: string; week_start: string | null; rating: number | null; quality_score: number | null; comments: string; source: string; simulated: boolean; status: string };
const NEXT: Record<string, string> = { pending: "approved", approved: "processing", processing: "paid" };

/** Start of last week's Saturday in the operational timezone (Europe/London), not UTC. */
function lastSaturday(timeZone = "Europe/London") {
  const parts = new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit", weekday: "short" }).formatToParts(new Date());
  const get = (t: string) => parts.find((p) => p.type === t)!.value;
  const local = new Date(Date.UTC(Number(get("year")), Number(get("month")) - 1, Number(get("day"))));
  const dow = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"].indexOf(get("weekday"));
  local.setUTCDate(local.getUTCDate() - ((dow + 1) % 7) - 7);
  return local.toISOString().slice(0, 10);
}
const err = (e: unknown) => toast.error((e as Error).message);

export default function OpsEarnings() {
  const qc = useQueryClient();
  const [status, setStatus] = useState("submitted");
  const [week, setWeek] = useState(lastSaturday());
  const [refs, setRefs] = useState<Record<string, string>>({});
  const recs = useQuery({ queryKey: ["work-records", status], queryFn: () => api<Rec[]>(`/ops/work-records${status ? `?status=${status}` : ""}`) });
  const payouts = useQuery({ queryKey: ["payouts"], queryFn: () => api<Payout[]>("/ops/payouts") });
  const fb = useQuery({ queryKey: ["feedback", "draft"], queryFn: () => api<Fb[]>("/ops/performance-feedback?status=draft") });
  const refresh = () => ["work-records", "payouts", "feedback"].forEach((k) => qc.invalidateQueries({ queryKey: [k] }));
  // Hours reported by the task platform are not verified: approving one confirms the hours were checked.
  const decide = useMutation({ mutationFn: (b: { id: string; approve: boolean; confirmHours?: boolean }) => post(`/ops/work-records/${b.id}/decide`, { approve: b.approve, reason: b.approve ? null : "Rejected on review", confirm_hours: !!b.confirmHours }), onSuccess: refresh, onError: err });
  const importWeek = useMutation({
    mutationFn: () => post<{ created: number; already_recorded: number; unavailable: number; failed: { code: string; message: string }[] }>("/ops/task-platform/import", { week_start: week }),
    onSuccess: (r) => { refresh(); toast.success(`Simulated import: ${r.created} new, ${r.already_recorded} already recorded, ${r.unavailable} unavailable`);
      if (r.failed?.length) toast.warning(`${r.failed.length} engagement(s) couldn't be imported`, { description: r.failed.map((f) => f.message).join(" · ") }); }, onError: err,
  });
  const prepare = useMutation({ mutationFn: () => post<Payout[]>("/ops/payouts/prepare", {}), onSuccess: (p) => { refresh(); toast.success(`${p.length} payout(s) prepared`); }, onError: err });
  const advance = useMutation({ mutationFn: (p: Payout) => post(`/ops/payouts/${p.id}/advance`, { status: NEXT[p.status], payment_reference: refs[p.id] || null }), onSuccess: refresh, onError: err });
  const publish = useMutation({ mutationFn: (id: string) => post(`/ops/performance-feedback/${id}/publish`), onSuccess: refresh, onError: err });

  return (
    <>
      <PageHeader title="Earnings and performance" subtitle="Approve work, prepare payouts and publish feedback. Approvals need a second person. No payments are executed here." />
      <Callout tone="warning" className="mb-6" title="Task-platform data is simulated in this build">Imported hours and tasks come from a mock provider. They are labelled Simulated wherever they appear, and platform-reported hours stay unverified until a person confirms them.</Callout>
      <div className="space-y-6">
        <Card className="space-y-3">
          <div className="flex flex-wrap items-end gap-2">
            <SectionHeader className="mr-auto" title="Work records" />
            <Select aria-label="Status" className="h-8 w-auto" value={status} onChange={(e) => setStatus(e.target.value)}><option value="submitted">Awaiting approval</option><option value="approved">Approved</option><option value="rejected">Rejected</option><option value="">All</option></Select>
            <Input type="date" aria-label="Week to import" value={week} onChange={(e) => setWeek(e.target.value)} className="h-8 w-40" />
            <Button size="sm" variant="secondary" loading={importWeek.isPending} onClick={() => importWeek.mutate()} className="h-auto min-h-8 max-w-full whitespace-normal py-1.5 text-left">Import week from task platform (simulated)</Button>
          </div>
          {recs.isLoading ? <Spinner /> : recs.isError ? <ErrorBox error={recs.error} /> : !recs.data?.length ? <Empty title="Nothing here" /> : (
            <div className="-mx-5 overflow-x-auto border-t border-border"><table className={tableClass}>
              <thead><tr>{["Expert", "Project", "Week", "Work", "Amount", "Source", "Status", ""].map((h, i) => <th key={h || i} scope="col" className={h === "Amount" ? "!text-right" : undefined}>{h}</th>)}</tr></thead>
              <tbody className="tnum">{recs.data.map((r) => (
                <tr key={r.id} className={r.hours_unverified ? "bg-warning-soft/40" : undefined}>
                  <td className="whitespace-nowrap font-medium">{r.expert_name}</td><td>{r.project_name}</td><td className="whitespace-nowrap">{r.week_start}</td>
                  <td className="whitespace-nowrap">{r.rate_unit === "task" ? `${r.units} tasks` : r.rate_unit === "fixed" ? "Fixed fee" : `${(r.minutes ?? 0) / 60}h`}{r.hours_unverified && <Badge tone="warning" className="ml-1.5">Hours unverified</Badge>}</td>
                  <td className="whitespace-nowrap text-right font-semibold">{amount(r.amount, r.currency)}</td>
                  <td>{r.simulated ? <Badge tone="warning">Simulated</Badge> : <Badge>manual</Badge>}</td>
                  <td><StatusBadge status={r.status === "approved" ? r.payment_status : r.status} /></td>
                  <td className="whitespace-nowrap">{r.status === "submitted" && <span className="flex gap-1"><Button size="sm" title={r.hours_unverified ? "Check these platform-reported hours against the timesheet first" : undefined} onClick={() => decide.mutate({ id: r.id, approve: true, confirmHours: r.hours_unverified })}>{r.hours_unverified ? "Confirm hours and approve" : "Approve"}</Button><Button size="sm" variant="ghost" onClick={() => decide.mutate({ id: r.id, approve: false })}>Reject</Button></span>}</td>
                </tr>
              ))}</tbody>
            </table></div>
          )}
        </Card>
        <Card className="space-y-3">
          <div className="flex items-center"><SectionHeader className="mr-auto" title="Payouts" description="Each currency is paid separately; no payment is executed here." /><Button size="sm" loading={prepare.isPending} onClick={() => prepare.mutate()}>Prepare closed periods</Button></div>
          {payouts.isError ? <ErrorBox error={payouts.error} /> : payouts.isLoading ? <Spinner /> : !payouts.data?.length ? <p className="text-sm text-muted">No payouts yet.</p> : payouts.data.map((p) => (
            <div key={p.id} className="flex flex-wrap items-center gap-2 border-t border-border pt-2 text-sm">
              <span className="font-medium">{p.expert_name}</span><span className="capitalize text-muted">{p.period.replace(":", " ")}</span><span className="tnum font-semibold">{amount(p.amount, p.currency)}</span><StatusBadge status={p.status} />
              {p.payment_reference && <span className="text-xs text-muted">ref {p.payment_reference}</span>}
              {NEXT[p.status] && <span className="ml-auto flex gap-1">
                {p.status === "processing" && <Input className="h-8 w-40" aria-label={`Payment reference for ${p.expert_name}`} placeholder="Payment reference" value={refs[p.id] ?? ""} onChange={(e) => setRefs({ ...refs, [p.id]: e.target.value })} />}
                <Button size="sm" variant="secondary" onClick={() => advance.mutate(p)}>Mark {NEXT[p.status]}</Button></span>}
            </div>
          ))}
        </Card>
        <Card className="space-y-2">
          <SectionHeader title="Feedback waiting to publish" />
          {fb.isError ? <ErrorBox error={fb.error} /> : fb.isLoading ? <Spinner /> : !fb.data?.length ? <p className="text-sm text-muted">None.</p> : fb.data.map((f) => (
            <div key={f.id} className="flex flex-wrap items-center gap-2 border-t border-border pt-2 text-sm">
              <span className="font-medium">{f.expert_name}</span>{f.week_start && <span>week of {f.week_start}</span>}{f.rating && <Badge>{f.rating}/5</Badge>}{f.quality_score != null && <Badge>quality {f.quality_score}</Badge>}{f.simulated && <Badge tone="warning">Simulated</Badge>}
              <span className="text-muted">{f.comments}</span><Button size="sm" className="ml-auto" onClick={() => publish.mutate(f.id)}>Publish to expert</Button>
            </div>
          ))}
        </Card>
      </div>
    </>
  );
}
