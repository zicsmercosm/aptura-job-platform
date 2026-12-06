"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { hrs, sourceLabel, type Capacity } from "@/components/availability";
import { Badge, Button, Card, Empty, ErrorBox, Input, PageHeader, Spinner, Textarea } from "@/components/ui";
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
    <div className="flex flex-wrap items-start gap-3 rounded-lg border border-border p-3 text-sm">
      <div className="min-w-56 flex-1"><Link className="font-medium text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link> · week of {r.week_start} {r.late && <Badge tone="warning">Late change</Badge>}<p className="text-muted">{r.reason}</p></div>
      <Textarea rows={1} className="min-w-56 flex-1" placeholder="How was it resolved? (e.g. hours moved to another expert)" value={note} onChange={(e) => setNote(e.target.value)} />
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
        actions={w && <div className="flex items-center gap-2">
          <Button size="sm" variant="secondary" onClick={() => setWeek(shift(w, -7))}>← Previous</Button>
          <Input type="date" value={w} onChange={(e) => setWeek(e.target.value)} className="w-40" />
          <Button size="sm" variant="secondary" onClick={() => setWeek(shift(w, 7))}>Next →</Button>
        </div>} />
      {(reviews.data?.length ?? 0) > 0 && (
        <Card className="mb-6 space-y-2" data-testid="availability-reviews">
          <p className="font-semibold">Reduced availability to review ({reviews.data!.length})</p>
          {reviews.data!.map((r) => <ReviewRow key={r.id} r={r} />)}
        </Card>
      )}
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : (
        <>
          <div className="mb-4 grid grid-cols-2 gap-3 sm:grid-cols-6">
            {[["Total", "total_minutes"], ["Committed", "committed_minutes"], ["Reserved", "reserved_minutes"], ["Spare", "spare_minutes"], ["Shortfall", "shortfall_minutes"]].map(([l, k]) => (
              <Card key={k} className="p-3"><p className="text-xs text-muted">{l}</p><p className="text-xl font-semibold">{hrs(q.data!.totals[k])}</p></Card>
            ))}
            <Card className="p-3"><p className="text-xs text-muted">Unknown availability</p><p className="text-xl font-semibold">{q.data!.totals.unknown_experts}</p></Card>
          </div>
          {q.data!.experts.length === 0 ? <Empty title="No commitments or availability for this week" /> : (
            <Card className="overflow-x-auto p-0">
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted"><tr>{["Expert", "Status", "Total", "Committed", "Reserved", "Spare", "Shortfall", "Projects"].map((h) => <th key={h} className="px-3 py-2 font-medium">{h}</th>)}</tr></thead>
                <tbody>{q.data!.experts.map((r) => (
                  <tr key={r.expert_id} className="border-t border-border" data-testid="capacity-row">
                    <td className="px-3 py-2"><Link className="text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.name}</Link>{r.profile_refresh.stale && <Badge tone="warning" className="ml-1">Profile stale</Badge>}</td>
                    <td className="px-3 py-2"><Badge tone={r.confirmed ? "success" : r.carried ? "warning" : "neutral"}>{sourceLabel(r.source)}</Badge>{r.review_status === "needs_review" && <Badge tone="danger" className="ml-1">Review</Badge>}</td>
                    <td className="px-3 py-2">{hrs(r.total_minutes)}</td><td className="px-3 py-2">{hrs(r.committed_minutes)}</td>
                    <td className="px-3 py-2">{hrs(r.reserved_minutes)}</td><td className="px-3 py-2">{r.spare_minutes == null ? "Unknown" : hrs(r.spare_minutes)}</td>
                    <td className={`px-3 py-2 ${r.shortfall_minutes ? "font-medium text-danger" : ""}`}>{hrs(r.shortfall_minutes)}</td>
                    <td className="px-3 py-2 text-xs text-muted">{r.commitments.map((c) => `${c.project_name} ${hrs(c.total_minutes)}`).join(", ") || "–"}</td>
                  </tr>
                ))}</tbody>
              </table>
            </Card>
          )}
          <p className="mt-3 text-xs text-muted">Carried-forward and assumed capacity equals commitments only, so it never shows spare hours. Unknown is not zero.</p>
        </>
      )}
    </>
  );
}
