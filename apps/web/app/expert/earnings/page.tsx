"use client";
import { useQuery } from "@tanstack/react-query";
import { FlaskConical } from "lucide-react";
import { Badge, Callout, Card, Empty, ErrorBox, PageHeader, PageSkeleton, SectionHeader, StatusBadge, tableClass, TableWrap } from "@/components/ui";
import { amount } from "@/lib/format";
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
          <p className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">{cur}</p>
          <dl className="grid grid-cols-2 gap-2 text-sm sm:grid-cols-5">{STATES.map(([k, l]) => <div key={k} className={`rounded-lg px-3 py-2.5 ${k === "paid" ? "bg-success-soft" : "bg-surface-2"}`}><dt className="text-xs text-muted">{l}</dt><dd className="tnum mt-0.5 font-semibold">{amount(d[k], cur)}</dd></div>)}</dl>
        </div>
      ))}
      {s.simulated_included && <Badge tone="warning" className="whitespace-normal"><FlaskConical className="size-3" aria-hidden />Includes simulated task-platform data (demo).</Badge>}
    </div>
  );
}

export default function EarningsPage() {
  const q = useQuery({ queryKey: ["my-earnings"], queryFn: () => api<View>("/me/earnings") });
  if (q.isLoading) return <PageSkeleton label="Loading earnings" rows={3} />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const v = q.data;
  return (
    <>
      <PageHeader title="Earnings and feedback" subtitle="Approved work, payment status and feedback. Each currency is shown separately." />
      <div className="space-y-6">
        <Card><EarningsSummary s={v.summary} /></Card>
        {Object.keys(v.payment_policies).length > 0 && (
          <Card className="space-y-1 text-sm"><SectionHeader className="mb-2" title="Payment policies" />
            {Object.entries(v.payment_policies).map(([p, x]) => <p key={p}>{p}: {x.frequency === "weekly" ? "weekly, after each Saturday–Friday week" : x.frequency === "on_acceptance" ? "when each piece of work is accepted (approved records become eligible for payout that day)" : `monthly; weeks ending on or before the ${x.monthly_cutoff_day}th are paid that month, later weeks the next month`}</p>)}
          </Card>
        )}
        <section className="space-y-3">
          <SectionHeader title="Work records" description="Rates are the ones in the terms version you accepted." />
          {v.records.length === 0 ? <Empty title="No work recorded yet" /> : (
            <TableWrap label="Work records">
              <table className={tableClass}>
                <thead><tr>{["Week", "Project", "Work", "Rate", "Amount", "Status", "Source"].map((h) => <th key={h} scope="col" className={h === "Amount" || h === "Work" ? "!text-right" : undefined}>{h}</th>)}</tr></thead>
                <tbody className="tnum">{v.records.map((r) => (
                  <tr key={r.id} data-testid="work-record">
                    <td className="whitespace-nowrap">{r.week_start}</td><td>{r.project_name}</td>
                    <td className="text-right">{r.rate_unit === "task" ? `${r.units} tasks` : `${(r.minutes ?? 0) / 60}h`}</td>
                    <td className="whitespace-nowrap">{amount(r.rate, r.currency)}/{r.rate_unit} <span className="text-xs text-muted">(terms v{r.terms_version})</span></td>
                    <td className="text-right font-semibold">{amount(r.amount, r.currency)}</td>
                    <td><StatusBadge status={r.payment_status} /></td>
                    <td>{r.simulated ? <Badge tone="warning">Simulated</Badge> : <Badge>{r.source === "manual" ? "Ops entry" : r.source}</Badge>}</td>
                  </tr>
                ))}</tbody>
              </table>
            </TableWrap>
          )}
          {v.not_reported.length > 0 && <Callout tone="neutral">Not reported yet (unavailable, not zero): {v.not_reported.map((x) => `${x.project_name} week of ${x.week_start}`).join("; ")}</Callout>}
        </section>
        <Card><SectionHeader className="mb-3" title="Payouts" />
          {v.payouts.length === 0 ? <p className="text-sm text-muted">None yet.</p> : (
            <ul className="divide-y divide-border text-sm">{v.payouts.map((p) => <li key={p.id} className="flex flex-wrap items-center gap-x-3 gap-y-1 py-2.5 first:pt-0"><span className="capitalize">{p.period.replace(":", " ")}</span><span className="tnum ml-auto font-semibold">{amount(p.amount, p.currency)}</span><StatusBadge status={p.status} />{p.payment_reference && <span className="w-full text-xs text-muted sm:w-auto">ref {p.payment_reference}</span>}</li>)}</ul>
          )}
          <p className="mt-2 text-xs text-muted">Aptura doesn&apos;t store your bank details here; payments are sent outside this platform.</p>
        </Card>
        <Card><SectionHeader className="mb-2" title="Performance feedback" />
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
