"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, ChevronLeft, ChevronRight } from "lucide-react";
import { hrs, SourceBadge, type Capacity } from "@/components/availability";
import { Badge, Button, Card, Empty, ErrorBox, Input, PageHeader, PageSkeleton, SectionHeader, tableClass, TableWrap, Textarea } from "@/components/ui";
import { cn } from "@/lib/cn";
import { api, post } from "@/lib/api";

type Row = Capacity & { expert_id: string; name: string; profile_refresh: { due: boolean; stale: boolean } };
type Overview = { week_start: string; current_week: string; timezone: string; totals: Record<string, number>; experts: Row[] };
type Review = { id: string; expert_id: string; name: string; week_start: string; reason: string; late: boolean };

function shift(d: string, days: number) {
  const x = new Date(d + "T12:00:00Z"); x.setUTCDate(x.getUTCDate() + days); return x.toISOString().slice(0, 10);
}

function ReviewRow({ r }: { r: Review }) {
  const qc = useQueryClient();
  const [note, setNote] = useState("");
  const m = useMutation({
    mutationFn: () => post(`/ops/availability-reviews/${r.id}/resolve`, { note }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["availability-reviews"] }); qc.invalidateQueries({ queryKey: ["capacity"] }); toast.success("Review resolved"); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <div className="flex flex-wrap items-start gap-3 rounded-lg border border-border bg-surface p-3 text-sm">
      <div className="min-w-56 flex-1"><Link className="font-medium text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link> · week of {r.week_start} {r.late && <Badge tone="warning">Late change</Badge>}<p className="mt-0.5 text-muted">{r.reason}</p></div>
      <Textarea rows={1} aria-label={`Resolution note for ${r.name}`} className="min-w-56 flex-1" placeholder="How was it resolved? (e.g. hours moved to another expert)" value={note} onChange={(e) => setNote(e.target.value)} />
      <Button size="sm" disabled={note.trim().length < 2} loading={m.isPending} onClick={() => m.mutate()}>Resolve</Button>
    </div>
  );
}

export default function CapacityPage() {
  const [week, setWeek] = useState<string | null>(null);
  const q = useQuery({ queryKey: ["capacity", week], queryFn: () => api<Overview>(`/ops/capacity${week ? `?week_start=${week}` : ""}`), refetchInterval: 10_000 });
  const reviews = useQuery({ queryKey: ["availability-reviews"], queryFn: () => api<Review[]>("/ops/availability-reviews"), refetchInterval: 10_000 });
  const w = q.data?.week_start;
  return (
    <>
      <PageHeader title="Workforce capacity" subtitle={q.data ? `Week of ${q.data.week_start} (Saturday to Friday, ${q.data.timezone})` : undefined}
        actions={w && <div className="flex min-w-0 items-center gap-2">
          <Button size="sm" variant="secondary" aria-label="Previous week" onClick={() => setWeek(shift(w, -7))}><ChevronLeft aria-hidden /><span className="max-sm:sr-only">Previous</span></Button>
          <Input type="date" aria-label="Week starting" value={w} onChange={(e) => setWeek(e.target.value)} className="h-8 w-40 min-w-0" />
          <Button size="sm" variant="secondary" aria-label="Next week" onClick={() => setWeek(shift(w, 7))}><span className="max-sm:sr-only">Next</span><ChevronRight aria-hidden /></Button>
        </div>} />
      {(reviews.data?.length ?? 0) > 0 && (
        <Card className="mb-6 space-y-3 border-warning-border bg-warning-soft/40" data-testid="availability-reviews">
          <SectionHeader icon={AlertTriangle} title={`Reduced availability to review (${reviews.data!.length})`} description="An expert declared fewer hours than they are committed to. Record how the gap was handled." />
          {reviews.data!.map((r) => <ReviewRow key={r.id} r={r} />)}
        </Card>
      )}
      {q.isLoading ? <PageSkeleton label="Loading capacity" rows={1} /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <dl className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
            {([["Total availability", "total_minutes", "border border-border-strong bg-surface"], ["Committed", "committed_minutes", "bg-chart-committed"], ["Reserved (offers)", "reserved_minutes", "bg-chart-reserved"], ["Spare", "spare_minutes", "bg-chart-spare"], ["Shortfall", "shortfall_minutes", "bg-chart-shortfall"]] as const).map(([l, k, sw]) => (
              <div key={k} className="rounded-xl border border-border bg-surface p-3 shadow-xs">
                <dt className="flex items-center gap-1.5 text-xs text-muted"><span className={`size-2 rounded-sm ${sw}`} aria-hidden />{l}</dt>
                <dd className={cn("tnum mt-1 text-xl font-semibold", k === "shortfall_minutes" && q.data!.totals[k] > 0 && "text-danger")}>{hrs(q.data!.totals[k])}</dd>
              </div>
            ))}
            <div className="rounded-xl border border-dashed border-border-strong bg-surface p-3">
              <dt className="flex items-center gap-1.5 text-xs text-muted"><span className="size-2 rounded-sm bg-[repeating-linear-gradient(135deg,var(--border-strong)_0_2px,transparent_2px_4px)]" aria-hidden />Unknown availability</dt>
              <dd className="tnum mt-1 text-xl font-semibold">{q.data!.totals.unknown_experts} <span className="text-xs font-normal text-muted">expert{q.data!.totals.unknown_experts === 1 ? "" : "s"}</span></dd>
            </div>
          </dl>
          {q.data!.experts.length === 0 ? <Empty title="No commitments or availability for this week" /> : (
            <TableWrap label="Capacity by expert">
              <table className={tableClass}>
                <thead><tr>{["Expert", "Availability", "Total", "Committed", "Reserved", "Spare", "Shortfall", "Projects"].map((h, i) => <th key={h} scope="col" className={i >= 2 && i <= 6 ? "!text-right" : undefined}>{h}</th>)}</tr></thead>
                <tbody className="tnum">{q.data!.experts.map((r) => (
                  <tr key={r.expert_id} data-testid="capacity-row">
                    <td className="whitespace-nowrap"><Link className="font-medium text-foreground hover:text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link>{r.profile_refresh.stale && <Badge tone="warning" className="ml-1.5">Profile stale</Badge>}</td>
                    <td><span className="flex flex-wrap gap-1"><SourceBadge source={r.source} />{r.review_status === "needs_review" && <Badge tone="danger">Review</Badge>}</span></td>
                    <td className={cn("text-right", r.total_minutes == null && "text-subtle")}>{hrs(r.total_minutes)}</td><td className="text-right">{hrs(r.committed_minutes)}</td>
                    <td className="text-right">{hrs(r.reserved_minutes)}</td><td className={cn("text-right", r.spare_minutes == null ? "text-subtle" : r.spare_minutes > 0 && "font-medium text-success")}>{r.spare_minutes == null ? "Unknown" : hrs(r.spare_minutes)}</td>
                    <td className={cn("text-right", r.shortfall_minutes ? "font-semibold text-danger" : "text-muted")}>{hrs(r.shortfall_minutes)}</td>
                    <td className="min-w-48 text-xs text-muted">{r.commitments.map((c) => `${c.project_name} ${hrs(c.total_minutes)}`).join(", ") || "–"}</td>
                  </tr>
                ))}</tbody>
              </table>
            </TableWrap>
          )}
          <p className="mt-3 text-xs text-muted">Carried-forward and assumed capacity equals commitments only, so it never shows spare hours. Unknown is not zero.</p>
        </>
      )}
    </>
  );
}
