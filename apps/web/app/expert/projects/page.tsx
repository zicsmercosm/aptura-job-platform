"use client";
import Link from "next/link";
import { useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { StepRow } from "@/components/step-runner";
import { Button, Card, DeclarationChecklist, type Declaration, Empty, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";
import { useMyProjects } from "@/lib/expert-queries";
import type { Membership } from "@/lib/types";

function ProjectCard({ m }: { m: Membership }) {
  const qc = useQueryClient();
  const [declared, setDeclared] = useState<string[]>([]);
  // Project declarations at the current project policy version (onboarding checkpoint); re-asked after a policy change.
  const decl = useQuery({
    queryKey: ["membership-declarations", m.id], enabled: ["invited", "assigned", "ready", "requirements_pending"].includes(m.status),
    queryFn: () => api<(Declaration & { declared: boolean })[]>(`/me/memberships/${m.id}/declarations`),
  });
  const outstanding = (decl.data ?? []).filter((d) => !d.declared);
  const respond = useMutation({ mutationFn: (accept: boolean) => post(`/me/invitations/${m.id}/respond`, { accept, declarations: declared }), onSuccess: () => qc.invalidateQueries() });
  const redeclare = useMutation({ mutationFn: () => post(`/me/memberships/${m.id}/declarations`, { declarations: declared }), onSuccess: () => { setDeclared([]); qc.invalidateQueries(); } });
  const t = m.terms;
  return (
    <Card>
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <h3 className="font-semibold">{["invited", "requirements_pending", "ready", "assigned"].includes(m.status) ? <Link className="hover:text-primary hover:underline" href={`/expert/projects/${m.project_id}`}>{m.project_name}</Link> : m.project_name}</h3>
          <p className="text-sm text-muted">{m.client_name ?? "Internal project"}</p>
        </div>
        <StatusBadge status={m.status} />
      </div>
      {t && (
        <dl className="mt-4 grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
          <div><dt className="text-muted">Role</dt><dd className="capitalize">{t.role}</dd></div>
          <div><dt className="text-muted">Rate</dt><dd>{t.currency} {t.rate} / {t.rate_unit}</dd></div>
          <div><dt className="text-muted">Hours / week</dt><dd>{t.weekly_hours ?? "Flexible"}</dd></div>
          <div><dt className="text-muted">Terms</dt><dd>v{t.version}{t.accepted_at ? ` · accepted ${date(t.accepted_at)}` : ""}</dd></div>
          {t.notes && <div className="col-span-full"><dt className="text-muted">Notes</dt><dd className="whitespace-pre-line">{t.notes}</dd></div>}
        </dl>
      )}
      {m.status === "invited" && (
        <div className="mt-4 space-y-3">
          <DeclarationChecklist items={outstanding} checked={declared} onChange={setDeclared} />
          <div className="flex gap-2">
            <Button size="sm" loading={respond.isPending} disabled={declared.length < outstanding.length} onClick={() => respond.mutate(true)}>Accept terms</Button>
            <Button size="sm" variant="secondary" onClick={() => respond.mutate(false)}>Decline</Button>
          </div>
        </div>
      )}
      {m.status !== "invited" && outstanding.length > 0 && (
        <div className="mt-4 space-y-3 rounded-lg border border-warning/40 p-3">
          <p className="text-sm">The project policy changed. Confirm the updated declarations to keep receiving work.</p>
          <DeclarationChecklist items={outstanding} checked={declared} onChange={setDeclared} />
          <Button size="sm" loading={redeclare.isPending} disabled={declared.length < outstanding.length} onClick={() => redeclare.mutate()}>Confirm declarations</Button>
          <ErrorBox error={redeclare.error} />
        </div>
      )}
      {m.steps.length > 0 && ["requirements_pending", "ready", "invited"].includes(m.status) && (
        <div className="mt-4 space-y-2">
          <p className="text-sm font-medium">Project tests</p>
          {m.steps.map((s) => <StepRow key={s.requirement_id} step={s} canStart={m.status === "requirements_pending" || s.status === "expired"} />)}
        </div>
      )}
      {m.status === "ready" && <p className="mt-4 text-sm text-muted">You&apos;re all set. Our team will confirm your assignment.</p>}
      {m.status === "removed" && m.end_reason && <p className="mt-3 text-sm text-muted">Ended {date(m.ended_at)}: {m.end_reason}</p>}
      <ErrorBox error={respond.error} />
    </Card>
  );
}

export default function MyProjects() {
  const { data, isLoading } = useMyProjects();
  if (isLoading) return <Spinner />;
  const groups = [
    { title: "Invitations", items: (data ?? []).filter((m) => ["invited", "requirements_pending", "ready"].includes(m.status)) },
    { title: "Current projects", items: (data ?? []).filter((m) => m.status === "assigned") },
    { title: "Past", items: (data ?? []).filter((m) => ["completed", "removed", "declined"].includes(m.status)) },
  ];
  return (
    <>
      <PageHeader title="Projects" />
      {!data?.length ? <Empty title="No projects yet">When our team invites you to a project, it shows up here.</Empty> : (
        <div className="space-y-8">
          {groups.filter((g) => g.items.length).map((g) => (
            <section key={g.title}><h2 className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">{g.title}</h2><div className="space-y-3">{g.items.map((m) => <ProjectCard key={m.id} m={m} />)}</div></section>
          ))}
        </div>
      )}
    </>
  );
}
