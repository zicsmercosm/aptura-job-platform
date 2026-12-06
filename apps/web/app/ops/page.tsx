"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, LinkButton, PageHeader, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

type D = {
  talent_pool: number; open_jobs: number; active_projects: number; staffed_experts: number;
  pipeline: Record<string, number>; attention: Record<string, number>;
  staffing_gaps: { id: string; name: string; assigned: number; capacity: number }[];
};

const ATTENTION: { key: string; label: string; href: string }[] = [
  { key: "applications_to_review", label: "Applications ready for a decision", href: "/ops/jobs" },
  { key: "assessments_to_review", label: "Assessments to review", href: "/ops/reviews" },
  { key: "identity_to_review", label: "Identity documents to verify", href: "/ops/onboarding" },
  { key: "offers_awaiting_expert", label: "Offers waiting on experts", href: "/ops/onboarding" },
  { key: "cv_processing_failed", label: "CVs that failed processing", href: "/ops/talent" },
  { key: "integrity_flags", label: "Experts with duplicate-account signals", href: "/ops/talent" },
  { key: "failed_background_jobs", label: "Failed background jobs", href: "/ops" },
];

export default function Dashboard() {
  const { data, isLoading } = useQuery({ queryKey: ["dashboard"], queryFn: () => api<D>("/ops/dashboard"), refetchInterval: 5000 });
  if (isLoading || !data) return <Spinner />;
  const items = ATTENTION.filter((a) => data.attention[a.key] > 0);
  return (
    <>
      <PageHeader title="Operations" subtitle="What needs attention right now." actions={<><LinkButton href="/ops/jobs/new" variant="secondary">New job</LinkButton><LinkButton href="/ops/projects/new">New project</LinkButton></>} />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[["Confirmed experts", data.talent_pool], ["Open jobs", data.open_jobs], ["Open projects", data.active_projects], ["Experts staffed", data.staffed_experts]].map(([l, v]) => (
          <Card key={l as string}><p className="text-sm text-muted">{l}</p><p className="mt-1 text-3xl font-semibold">{v}</p></Card>
        ))}
      </div>
      <div className="mt-6 grid gap-6 lg:grid-cols-2">
        <Card>
          <h2 className="font-semibold">Needs attention</h2>
          {items.length === 0 ? <p className="mt-3 text-sm text-muted">Nothing waiting. 🎉</p> : (
            <ul className="mt-3 divide-y divide-border">
              {items.map((a) => (
                <li key={a.key}><Link href={a.href} className="flex items-center justify-between py-2.5 text-sm hover:text-primary"><span>{a.label}</span><span className="rounded-full bg-warning-soft px-2.5 py-0.5 font-semibold text-warning">{data.attention[a.key]}</span></Link></li>
              ))}
            </ul>
          )}
        </Card>
        <Card>
          <h2 className="font-semibold">Application pipeline</h2>
          <div className="mt-4 space-y-3">
            {[["In assessment", "assessing"], ["Under review", "under_review"], ["Accepted", "accepted"], ["Declined / closed", "rejected"]].map(([l, k]) => {
              const max = Math.max(1, ...Object.values(data.pipeline));
              return (
                <div key={k} className="grid grid-cols-[140px_1fr_40px] items-center gap-3 text-sm">
                  <span className="text-muted">{l}</span>
                  <div className="h-2.5 rounded-full bg-surface-2"><div className="h-2.5 rounded-full bg-primary" style={{ width: `${(100 * data.pipeline[k]) / max}%` }} /></div>
                  <span className="text-right font-medium">{data.pipeline[k]}</span>
                </div>
              );
            })}
          </div>
          {data.staffing_gaps.length > 0 && (
            <>
              <h3 className="mt-6 text-sm font-semibold">Projects needing experts</h3>
              <ul className="mt-2 space-y-1 text-sm">{data.staffing_gaps.map((g) => <li key={g.id} className="flex justify-between"><Link className="hover:text-primary" href={`/ops/projects/${g.id}`}>{g.name}</Link><span className="text-muted">{g.assigned}/{g.capacity} staffed</span></li>)}</ul>
            </>
          )}
        </Card>
      </div>
    </>
  );
}
