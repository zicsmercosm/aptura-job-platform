"use client";
import Link from "next/link";
import { Badge, Card, Empty, LinkButton, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { useProjects } from "@/lib/ops-queries";

export default function Projects() {
  const { data, isLoading } = useProjects();
  return (
    <>
      <PageHeader title="Projects" subtitle="Client work that needs staffing." actions={<LinkButton href="/ops/projects/new">New project</LinkButton>} />
      {isLoading ? <Spinner /> : !data?.length ? <Empty title="No projects yet" action={<LinkButton href="/ops/projects/new">Create a project</LinkButton>} /> : (
        <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
          {data.map((p) => {
            const pct = Math.min(100, Math.round((100 * p.assigned_count) / p.capacity));
            return (
              <Link key={p.id} href={`/ops/projects/${p.id}`}>
                <Card className="h-full space-y-3 transition hover:border-primary">
                  <div className="flex items-start justify-between gap-2"><div><p className="font-semibold">{p.name}</p><p className="text-sm text-muted">{p.client_name ?? "Internal"}</p></div><StatusBadge status={p.status} /></div>
                  <div>
                    <div className="mb-1 flex justify-between text-xs text-muted"><span>Staffed</span><span>{p.assigned_count} / {p.capacity}</span></div>
                    <div className="h-2 rounded-full bg-surface-2"><div className={`h-2 rounded-full ${pct >= 100 ? "bg-success" : "bg-primary"}`} style={{ width: `${pct}%` }} /></div>
                  </div>
                  <div className="flex flex-wrap gap-1.5">{p.mandatory_skills.map((s) => <Badge key={s} tone="info">{s}</Badge>)}{p.domains.map((d) => <Badge key={d}>{d}</Badge>)}</div>
                </Card>
              </Link>
            );
          })}
        </div>
      )}
    </>
  );
}
