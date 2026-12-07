"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useMemo, useState } from "react";
import type { DetectorStatus, Signal } from "@/components/integrity-panel";
import { StaggerGroup, StaggerItem } from "@/components/motion";
import { Badge, Button, Card, Empty, ErrorBox, Field, Input, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Row = Signal & {
  expert_name: string | null; action_required: "review" | "awaiting_expert" | "decide" | "none";
  context: { subject_label: string | null; subject_kind: string; projects: { id: string; name: string }[]; submitted_at: string | null; subject_link: string | null; reusable_qualification: boolean };
};
type Queue = { detector: DetectorStatus; signals: Row[]; facets: { projects: { id: string; name: string }[] } };

const ACTION_LABEL: Record<Row["action_required"], string> = { review: "Needs review", awaiting_expert: "Waiting for the expert", decide: "Ready to decide", none: "Closed" };
const ACTION_TONE: Record<Row["action_required"], "warning" | "info" | "success" | "neutral"> = { review: "warning", awaiting_expert: "info", decide: "success", none: "neutral" };

export default function IntegrityQueue() {
  const [f, setF] = useState({ status: "open", project_id: "", subject_type: "", action: "", since: "", until: "" });
  const [group, setGroup] = useState<"project" | "submission" | "none">("project");
  const params = new URLSearchParams(Object.entries(f).filter(([, v]) => v) as [string, string][]);
  const q = useQuery({ queryKey: ["integrity-queue", f], queryFn: () => api<Queue>(`/ops/integrity?${params}`), placeholderData: (p) => p });
  const set = (p: Partial<typeof f>) => setF({ ...f, ...p });
  const groups = useMemo(() => {
    const rows = q.data?.signals ?? [];
    if (group === "none") return [{ key: "all", label: "All signals", rows }];
    const NONE = "Not tied to a project";
    const m = new Map<string, { key: string; label: string; rows: Row[] }>();
    for (const r of rows) {
      const keys = group === "project"
        ? (r.context.projects.length ? r.context.projects.map((p) => ({ key: `p:${p.id}`, label: p.name })) : [{ key: "none", label: NONE }])
        : [{ key: `s:${r.subject_type}:${r.subject_id}`, label: r.context.subject_label ?? (r.subject_type === "proposal" ? "Proposal" : "Assessment attempt") }];
      for (const k of keys) {
        const g = m.get(k.key) ?? { ...k, rows: [] };
        g.rows.push(r);
        m.set(k.key, g);
      }
    }
    return [...m.values()].sort((a, b) => (a.key === "none" ? 1 : b.key === "none" ? -1 : a.label.localeCompare(b.label)));
  }, [q.data, group]);
  return (
    <>
      <PageHeader title="Integrity review" subtitle="Signals on submissions. Each is a prompt for a person, never an automatic penalty. Assessments are reusable qualifications, so a signal can relate to several projects or none." />
      <Card className="mb-4 grid gap-3 sm:grid-cols-3 lg:grid-cols-7" data-testid="integrity-filters">
        <Field label="Status" htmlFor="f-status"><Select id="f-status" value={f.status} onChange={(e) => set({ status: e.target.value })}>
          {[["open", "Open"], ["shared", "Shared"], ["responded", "Responded"], ["confirmed_violation", "Confirmed"], ["dismissed", "Dismissed"], ["", "All"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></Field>
        <Field label="Project" htmlFor="f-project"><Select id="f-project" value={f.project_id} onChange={(e) => set({ project_id: e.target.value })}>
          <option value="">All projects</option>{q.data?.facets.projects.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
        <Field label="Submission" htmlFor="f-type"><Select id="f-type" value={f.subject_type} onChange={(e) => set({ subject_type: e.target.value })}>
          <option value="">Assessments and proposals</option><option value="attempt">Assessment attempts</option><option value="proposal">Proposals</option></Select></Field>
        <Field label="Action required" htmlFor="f-action"><Select id="f-action" value={f.action} onChange={(e) => set({ action: e.target.value })}>
          <option value="">Any</option>{Object.entries(ACTION_LABEL).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</Select></Field>
        <Field label="From" htmlFor="f-since"><Input id="f-since" type="date" value={f.since} onChange={(e) => set({ since: e.target.value })} /></Field>
        <Field label="To" htmlFor="f-until"><Input id="f-until" type="date" value={f.until} onChange={(e) => set({ until: e.target.value })} /></Field>
        <Field label="Group by" htmlFor="f-group"><Select id="f-group" value={group} onChange={(e) => setGroup(e.target.value as typeof group)}>
          <option value="project">Project</option><option value="submission">Assessment or proposal</option><option value="none">No grouping</option></Select></Field>
      </Card>
      {q.data && <p className="mb-3 text-sm text-muted">AI-content detector: {q.data.detector.note}.</p>}
      {q.isLoading ? <Spinner /> : <ErrorBox error={q.error} />}
      {q.data && (q.data.signals.length === 0 ? <Empty title="Nothing matches these filters" action={<Button size="sm" variant="secondary" onClick={() => setF({ status: "", project_id: "", subject_type: "", action: "", since: "", until: "" })}>Clear filters</Button>} /> : (
        <div className="space-y-6">
          {groups.map(({ key, label, rows }) => (
            <section key={key}>
              <h2 className="mb-2 flex items-center gap-2 text-sm font-semibold uppercase tracking-wide text-muted">{label} <Badge>{rows.length}</Badge></h2>
              <StaggerGroup className="space-y-2">
                {rows.map((s) => (
                  <StaggerItem key={`${name}-${s.id}`}>
                    <Card className="flex flex-wrap items-center justify-between gap-3" data-testid="integrity-row">
                      <div className="min-w-0">
                        <Link className="font-medium hover:text-primary hover:underline" href={s.context.subject_link ?? (s.subject_type === "proposal" ? `/ops/proposals/${s.subject_id}` : `/ops/reviews/${s.subject_id}`)}>{s.kind_label}</Link>
                        <p className="text-sm text-muted">{s.context.subject_label ?? (s.subject_type === "proposal" ? "Proposal" : "Assessment attempt")}{s.expert_name ? ` · ${s.expert_name}` : ""} · {dateTime(s.created_at)}</p>
                        <p className="mt-0.5 flex flex-wrap gap-1 text-xs">
                          {s.context.projects.length ? s.context.projects.map((p) => <Badge key={p.id}>{p.name}</Badge>) : <Badge>Not tied to a project</Badge>}
                          {s.context.reusable_qualification && <Badge tone="info">Reusable qualification</Badge>}
                        </p>
                      </div>
                      <div className="flex items-center gap-2">{s.details?.simulated === true && <Badge tone="warning">Simulated</Badge>}<Badge tone={ACTION_TONE[s.action_required]}>{ACTION_LABEL[s.action_required]}</Badge><StatusBadge status={s.status} /></div>
                    </Card>
                  </StaggerItem>
                ))}
              </StaggerGroup>
            </section>
          ))}
        </div>
      ))}
    </>
  );
}
