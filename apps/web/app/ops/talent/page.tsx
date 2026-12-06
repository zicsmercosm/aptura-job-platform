"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useDeferredValue, useState } from "react";
import { CheckCircle2, FolderKanban, Layers, SlidersHorizontal, XCircle } from "lucide-react";
import { Badge, Card, Empty, Field, Input, PageSkeleton, PageHeader, SectionHeader, Select, StatusBadge, TagInput } from "@/components/ui";
import { api } from "@/lib/api";
import { useAssessments, usePools, useProjects } from "@/lib/ops-queries";

type Row = {
  id: string; full_name: string; headline: string | null; years_experience: number | null; country: string | null;
  skills: string[]; domains: string[]; profile_confirmed: boolean;
  scores: { assessment: string; score: number; status: string }[]; projects: { name: string; status: string }[];
  pools: string[]; readiness: string; readiness_blockers: string[]; open_flags: number;
};

export default function Talent() {
  const [q, setQ] = useState("");
  const [skills, setSkills] = useState<string[]>([]);
  const [domain, setDomain] = useState("");
  const [assessment, setAssessment] = useState("");
  const [minScore, setMinScore] = useState("");
  const [project, setProject] = useState("");
  const [pool, setPool] = useState("");
  const [readyOnly, setReadyOnly] = useState(false);
  const dq = useDeferredValue(q);
  const dDomain = useDeferredValue(domain);
  const params = new URLSearchParams();
  if (dq) params.set("q", dq);
  skills.forEach((s) => params.append("skills", s));
  if (dDomain) params.set("domain", dDomain);
  if (assessment) params.set("assessment_id", assessment);
  if (assessment && minScore) params.set("min_score", minScore);
  if (project) params.set("past_project_id", project);
  if (pool) params.set("pool_id", pool);
  if (readyOnly) params.set("ready_only", "true");
  const qs = params.toString();
  const { data, isLoading } = useQuery({ queryKey: ["talent", qs], queryFn: () => api<Row[]>(`/ops/talent?${qs}`), placeholderData: (p) => p });
  const assessments = useAssessments();
  const projects = useProjects();
  const pools = usePools();

  return (
    <>
      <PageHeader title="Talent pool" subtitle="Search everyone by evidence: skills, domains, scores, past projects and readiness." />
      <div className="grid gap-6 lg:grid-cols-[260px_minmax(0,1fr)]">
        <Card className="h-fit space-y-4 lg:sticky lg:top-20">
          <SectionHeader icon={SlidersHorizontal} title="Filters" />
          <Field label="Search" htmlFor="tq"><Input id="tq" value={q} onChange={(e) => setQ(e.target.value)} placeholder="e.g. cardiology python" /></Field>
          <Field label="Has all skills" htmlFor="tskills"><TagInput id="tskills" value={skills} onChange={setSkills} placeholder="Add skill, Enter" /></Field>
          <Field label="Domain" htmlFor="tdomain"><Input id="tdomain" value={domain} onChange={(e) => setDomain(e.target.value)} placeholder="e.g. Finance" /></Field>
          <Field label="Passed assessment" htmlFor="tass"><Select id="tass" value={assessment} onChange={(e) => setAssessment(e.target.value)}><option value="">Any</option>{assessments.data?.map((a) => <option key={a.id} value={a.id}>{a.name}</option>)}</Select></Field>
          {assessment && <Field label="Minimum score" htmlFor="tmin"><Input id="tmin" type="number" min={0} max={100} value={minScore} onChange={(e) => setMinScore(e.target.value)} /></Field>}
          <Field label="Worked on project" htmlFor="tproj"><Select id="tproj" value={project} onChange={(e) => setProject(e.target.value)}><option value="">Any</option>{projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <Field label="Pool" htmlFor="tpool"><Select id="tpool" value={pool} onChange={(e) => setPool(e.target.value)}><option value="">Any</option>{pools.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}</Select></Field>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" className="size-4 accent-[var(--primary)]" checked={readyOnly} onChange={(e) => setReadyOnly(e.target.checked)} /> Ready to staff only</label>
        </Card>
        <div>
          {isLoading ? <PageSkeleton label="Searching the talent pool" rows={3} /> : !data?.length ? <Empty title="No matching experts">Try removing a filter.</Empty> : (
            <>
              <p className="tnum mb-3 text-sm text-muted" role="status">{data.length} expert{data.length === 1 ? "" : "s"}</p>
              <div className="space-y-3">
                {data.map((r) => (
                  <Card key={r.id} className="space-y-3" data-testid="talent-row">
                    <div className="flex flex-wrap items-start justify-between gap-2">
                      <div className="min-w-0">
                        <span className="flex flex-wrap items-center gap-2">
                          <Link className="font-semibold hover:text-primary hover:underline" href={`/ops/experts/${r.id}`}>{r.full_name}</Link>
                          {r.open_flags > 0 && <Badge tone="warning">{r.open_flags} open signal{r.open_flags > 1 ? "s" : ""} to review</Badge>}
                        </span>
                        <p className="text-sm text-muted">{[r.headline, r.country, r.years_experience != null ? `${r.years_experience} yrs` : null].filter(Boolean).join(" · ")}</p>
                      </div>
                      <span className="flex items-center gap-1.5 text-xs text-muted" title={r.readiness_blockers.join("\n") || undefined}>Onboarding <StatusBadge status={r.profile_confirmed ? r.readiness : "draft"} /></span>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      {r.skills.slice(0, 8).map((s) => <Badge key={s} tone="info">{s}</Badge>)}
                      {r.skills.length > 8 && <Badge>+{r.skills.length - 8} more</Badge>}
                      {r.domains.map((d) => <Badge key={d} className="bg-surface"><Layers className="size-3" aria-hidden />{d}</Badge>)}
                    </div>
                    {(r.scores.length > 0 || r.projects.length > 0 || r.pools.length > 0) && (
                      <div className="flex flex-wrap gap-x-4 gap-y-1.5 border-t border-border pt-2.5 text-xs text-muted">
                        {r.scores.map((s, i) => <span key={i} className="inline-flex items-center gap-1">{s.status === "passed" ? <CheckCircle2 className="size-3.5 text-success" aria-label="Passed" /> : <XCircle className="size-3.5 text-danger" aria-label="Not passed" />}{s.assessment} <span className="tnum font-medium text-foreground">{s.score}%</span></span>)}
                        {r.projects.map((p, i) => <span key={`p${i}`} className="inline-flex items-center gap-1"><FolderKanban className="size-3.5" aria-hidden />{p.name} ({p.status})</span>)}
                        {r.pools.map((p) => <span key={p}>Pool: {p}</span>)}
                      </div>
                    )}
                  </Card>
                ))}
              </div>
            </>
          )}
        </div>
      </div>
    </>
  );
}
