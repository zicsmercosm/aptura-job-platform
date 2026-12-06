"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card } from "@/components/ui";
import { api } from "@/lib/api";

type Summary = { available: false; reason: string } | { available: true; by_currency: Record<string, Record<string, string>>; simulated_included: boolean };

export function EarningsCard() {
  const q = useQuery({ queryKey: ["dashboard"], queryFn: () => api<{ earnings: Summary }>("/me/dashboard") });
  const s = q.data?.earnings;
  return (
    <Card className="md:col-span-2" data-testid="earnings-card">
      <div className="flex items-center justify-between"><h2 className="font-semibold">Earnings</h2><Link className="text-sm text-primary hover:underline" href="/expert/earnings">Details</Link></div>
      {q.isLoading ? <p className="mt-2 text-sm text-muted">Loading…</p> : q.isError ? <p className="mt-2 text-sm text-danger">Couldn&apos;t load earnings. <button className="underline" onClick={() => q.refetch()}>Try again</button></p> : !s ? null : !s.available ? <p className="mt-2 text-sm text-muted">Unavailable: {s.reason}.</p> : (
        <ul className="mt-2 grid gap-2 text-sm sm:grid-cols-2">
          {Object.entries(s.by_currency).map(([cur, d]) => (
            <li key={cur}><span className="font-medium">{cur}</span>: awaiting approval {d.awaiting_approval} · pending payout {d.pending} · in progress {(Number(d.approved) + Number(d.processing)).toFixed(2)} · paid {d.paid}</li>
          ))}
          {s.simulated_included && <li className="text-xs text-warning">Includes simulated task-platform data.</li>}
        </ul>
      )}
    </Card>
  );
}
