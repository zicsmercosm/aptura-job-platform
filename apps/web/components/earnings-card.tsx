"use client";
import { useQuery } from "@tanstack/react-query";
import { Banknote, FlaskConical } from "lucide-react";
import Link from "next/link";
import { Badge, Card, LoadError, SectionHeader, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import { amount } from "@/lib/format";

type Summary = { available: false; reason: string } | { available: true; by_currency: Record<string, Record<string, string>>; simulated_included: boolean };

/** Totals per currency, never converted or summed across currencies. Stages mirror the earnings page. */
export function EarningsCard({ className }: { className?: string }) {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api<{ earnings: Summary }>("/me/dashboard") });
  const s = q.data?.earnings;
  return (
    <Card className={className ?? "md:col-span-2"} data-testid="earnings-card">
      <SectionHeader icon={Banknote} title="Earnings" action={<Link className="text-[13px] font-medium text-primary hover:underline" href="/expert/earnings">Details</Link>}
        description={s?.available && s.simulated_included ? undefined : "Approved work and payouts, by currency."} />
      {q.isLoading ? <div className="mt-4 space-y-2"><Skeleton className="h-4 w-full" /><Skeleton className="h-4 w-2/3" /></div>
        : q.isError ? <div className="mt-3"><LoadError what="earnings" onRetry={() => q.refetch()} /></div>
        : !s ? null : !s.available ? <p className="mt-3 text-sm text-muted">Unavailable: {s.reason}.</p> : (
          <div className="mt-4 space-y-4">
            {s.simulated_included && <Badge tone="warning" className="whitespace-normal"><FlaskConical className="size-3" aria-hidden />Includes simulated task-platform data.</Badge>}
            {Object.keys(s.by_currency).length === 0 && <p className="text-sm text-muted">No earnings yet.</p>}
            {Object.entries(s.by_currency).map(([cur, d]) => (
              <dl key={cur} className="grid grid-cols-2 gap-3 sm:grid-cols-4" aria-label={`${cur} earnings`}>
                {[["Awaiting approval", d.awaiting_approval], ["Pending payout", d.pending], ["In progress", (Number(d.approved) + Number(d.processing)).toFixed(2)], ["Paid", d.paid]].map(([l, v]) => (
                  <div key={l} className="rounded-lg bg-surface-2 px-3 py-2.5">
                    <dt className="text-xs text-muted">{l}</dt>
                    <dd className="tnum mt-0.5 font-semibold">{amount(v, cur)}</dd>
                  </div>
                ))}
              </dl>
            ))}
          </div>
        )}
    </Card>
  );
}
