"use client";
import { useQuery } from "@tanstack/react-query";
import { Badge, Card, Empty, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

type Rec = { id: string; project_name: string; week_start: string; minutes: number | null; units: number | null; rate: string; currency: string;
  rate_unit: string; terms_version: number; amount: string; period: string; source: string; simulated: boolean; status: string; payment_status: string };
type View = {
  summary: { available: false; reason: string } | { available: true; by_currency: Record<string, Record<string, string>>; simulated_included: boolean };
  records: Rec[]; not_reported: { project_name: string; week_start: string }[];
  payouts: { id: string; currency: string; frequency: string; period: string; amount: string; status: string; paid_at: string | null; payment_reference: string | null }[];
  payment_policies: Record<string, { frequency: string; monthly_cutoff_day: number | null }>;
  feedback: { project_name: string; week_start: string | null; rating: number | null; quality_score: number | null; comments: string; source: string; simulated: boolean }[];
};
const STATES = [["awaiting_approval", "Awaiting approval"], ["pending", "Approved, pending payout"], ["approved", "Payout authorised"], ["processing", "Processing"], ["paid", "Paid"]] as const;

export function EarningsSummary({ s }: { s: View["summary"] }) {
  if (!s.available) return <p className="text-sm text-muted">Unavailable: {s.reason}.</p>;
  return (
    <div className="space-y-3">
      {Object.entries(s.by_currency).map(([cur, d]) => (
        <div key={cur}>
          <p className="mb-1 text-xs font-semibold uppercase text-muted">{cur}</p>
          <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">{STATES.map(([k, l]) => <div key={k}><dt className="text-xs text-muted">{l}</dt><dd className="font-medium">{cur} {d[k]}</dd></div>)}</dl>
        </div>
      ))}
      {s.simulated_included && <p className="text-xs text-warning">Includes simulated task-platform data (demo).</p>}
    </div>
  );
}

export default function EarningsPage() {
  const q = useQuery({ queryKey: ["my-earnings"], queryFn: () => api<View>("/me/earnings") });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const v = q.data;
  return (
    <>
      <PageHeader title="Earnings and feedback" subtitle="Approved work, payment status and feedback. Each currency is shown separately." />
      <div className="space-y-6">
        <Card><EarningsSummary s={v.summary} /></Card>
        {Object.keys(v.payment_policies).length > 0 && (
          <Card className="text-sm"><p className="mb-1 font-semibold">Payment policies</p>
            {Object.entries(v.payment_policies).map(([p, x]) => <p key={p}>{p}: {x.frequency === "weekly" ? "weekly, after each Saturday–Friday week" : x.frequency === "on_acceptance" ? "when each piece of work is accepted (approved records become eligible for payout that day)" : `monthly; weeks ending on or before the ${x.monthly_cutoff_day}th are paid that month, later weeks the next month`}</p>)}
          </Card>
        )}
        <Card className="overflow-x-auto p-0">
          <p className="px-4 pt-4 font-semibold">Work records</p>
          {v.records.length === 0 ? <p className="p-4 text-sm text-muted">No work recorded yet.</p> : (
            <table className="mt-2 w-full text-sm">
              <thead className="text-left text-xs text-muted"><tr>{["Week", "Project", "Work", "Rate", "Amount", "Status", "Source"].map((h) => <th key={h} className="px-4 py-2 font-medium">{h}</th>)}</tr></thead>
              <tbody>{v.records.map((r) => (
                <tr key={r.id} className="border-t border-border" data-testid="work-record">
                  <td className="px-4 py-2">{r.week_start}</td><td className="px-4 py-2">{r.project_name}</td>
                  <td className="px-4 py-2">{r.rate_unit === "task" ? `${r.units} tasks` : `${(r.minutes ?? 0) / 60}h`}</td>
                  <td className="px-4 py-2">{r.currency} {r.rate}/{r.rate_unit} <span className="text-xs text-muted">(terms v{r.terms_version})</span></td>
                  <td className="px-4 py-2 font-medium">{r.currency} {r.amount}</td>
                  <td className="px-4 py-2"><StatusBadge status={r.payment_status} /></td>
                  <td className="px-4 py-2">{r.simulated ? <Badge tone="warning">Simulated</Badge> : <Badge>{r.source === "manual" ? "Ops entry" : r.source}</Badge>}</td>
                </tr>
              ))}</tbody>
            </table>
          )}
          {v.not_reported.length > 0 && <p className="px-4 pb-4 pt-2 text-xs text-muted">Not reported yet (unavailable, not zero): {v.not_reported.map((x) => `${x.project_name} week of ${x.week_start}`).join("; ")}</p>}
        </Card>
        <Card><p className="mb-2 font-semibold">Payouts</p>
          {v.payouts.length === 0 ? <p className="text-sm text-muted">None yet.</p> : (
            <ul className="space-y-1 text-sm">{v.payouts.map((p) => <li key={p.id} className="flex flex-wrap items-center gap-2">{p.period.replace(":", " ")} · <span className="font-medium">{p.currency} {p.amount}</span> <StatusBadge status={p.status} />{p.payment_reference && <span className="text-xs text-muted">ref {p.payment_reference}</span>}</li>)}</ul>
          )}
          <p className="mt-2 text-xs text-muted">Aptura doesn&apos;t store your bank details here; payments are sent outside this platform.</p>
        </Card>
        <Card><p className="mb-2 font-semibold">Performance feedback</p>
          {v.feedback.length === 0 ? <Empty title="No feedback yet" /> : v.feedback.map((f, i) => (
            <div key={i} className="border-t border-border py-2 text-sm first:border-0">
              <p className="font-medium">{f.project_name}{f.week_start && ` · week of ${f.week_start}`} {f.rating && <Badge>{f.rating}/5</Badge>} {f.quality_score != null && <Badge>quality {f.quality_score}</Badge>} {f.simulated && <Badge tone="warning">Simulated</Badge>}</p>
              {f.comments && <p className="text-muted">{f.comments}</p>}
            </div>
          ))}
        </Card>
      </div>
    </>
  );
}
