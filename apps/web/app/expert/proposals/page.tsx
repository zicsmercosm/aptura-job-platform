"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Callout, Card, Empty, ErrorBox, Field, PageHeader, PageSkeleton, SectionHeader, Select, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";
import type { Proposal, ProposalForm } from "@/lib/proposals";

function FormCard({ f }: { f: ProposalForm }) {
  const router = useRouter();
  const [role, setRole] = useState(f.roles.find((r) => r.eligible)?.id ?? f.roles[0]?.id ?? "");
  const [category, setCategory] = useState(f.categories.find((c) => !c.full)?.id ?? "");
  const start = useMutation({
    mutationFn: () => post<Proposal>(`/me/proposal-forms/${f.id}/proposals`, { role, category: category || null }),
    onSuccess: (p) => router.push(`/expert/proposals/${p.id}`),
  });
  const chosen = f.roles.find((r) => r.id === role);
  return (
    <Card className="space-y-3">
      <div>
        <h3 className="font-semibold">{f.title}</h3>
        <p className="text-sm text-muted">{f.project_name} · form v{f.version} · {f.sections.length} steps</p>
      </div>
      {f.instructions && <p className="whitespace-pre-wrap text-sm leading-relaxed">{f.instructions}</p>}
      {f.categories.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted">Category availability</p>
          <ul className="flex flex-wrap gap-1.5">{f.categories.map((c) => (
            <li key={c.id}><Badge dot tone={c.full ? "neutral" : "success"}>{c.label}: {c.full ? "full" : c.quota != null ? `open (quota ${c.quota})` : "open"}</Badge></li>
          ))}</ul>
        </div>
      )}
      <div className="grid gap-3 sm:grid-cols-2">
        <Field label="Role" htmlFor={`role-${f.id}`}>
          <Select id={`role-${f.id}`} value={role} onChange={(e) => setRole(e.target.value)}>
            {f.roles.map((r) => <option key={r.id} value={r.id}>{r.label}{r.eligible === false ? " (qualification needed)" : ""}</option>)}
          </Select>
        </Field>
        {f.categories.length > 0 && (
          <Field label="Category" htmlFor={`cat-${f.id}`}>
            <Select id={`cat-${f.id}`} value={category} onChange={(e) => setCategory(e.target.value)}>
              {f.categories.map((c) => <option key={c.id} value={c.id} disabled={c.full}>{c.label}{c.full ? " (full)" : ""}</option>)}
            </Select>
          </Field>
        )}
      </div>
      {chosen?.missing && chosen.missing.length > 0 && <Callout tone="warning" title="Qualification needed for this role">{chosen.missing.join(" ")}</Callout>}
      <p className="text-xs text-muted">This form accepts proposals while you have fewer than <span className="tnum">{f.max_open_per_expert}</span> open proposal{f.max_open_per_expert === 1 ? "" : "s"} in total, across all forms.</p>
      <ErrorBox error={start.error} />
      <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>Start or resume proposal</Button>
    </Card>
  );
}

export default function MyProposals() {
  const forms = useQuery({ queryKey: ["proposal-forms"], queryFn: () => api<ProposalForm[]>("/me/proposal-forms") });
  const mine = useQuery({ queryKey: ["my-proposals"], queryFn: () => api<Proposal[]>("/me/proposals") });
  if (forms.isLoading || mine.isLoading) return <PageSkeleton label="Loading proposals" rows={2} />;
  const open = (mine.data ?? []).filter((p) => ["draft", "submitted"].includes(p.status)).length;
  return (
    <>
      <PageHeader title="Project proposals" subtitle="Propose work for a specific project. This is separate from qualification tests and from task work: an accepted proposal doesn't count as passing an assessment." />
      <ErrorBox error={forms.error || mine.error} />
      <SectionHeader className="mb-3 mt-2" title={<>Your proposals <Badge className="tnum">{open} open</Badge></>} />
      {(mine.data ?? []).length === 0 ? <Empty title="No proposals yet" /> : (
        <div className="mb-8 space-y-2">
          {mine.data!.map((p) => (
            <Card key={p.id} className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <Link className="font-medium hover:text-primary hover:underline" href={`/expert/proposals/${p.id}`}>{p.title}</Link>
                <p className="text-sm text-muted">{p.project_name} · {p.role}{p.category ? ` · ${p.category}` : ""} · {p.submitted_at ? `submitted ${date(p.submitted_at)}` : "draft"}</p>
                {p.decision_reason && <p className="text-sm">{p.decision_reason}</p>}
              </div>
              <StatusBadge status={p.status} />
            </Card>
          ))}
        </div>
      )}
      <SectionHeader className="mb-3" title="Open for proposals" description="Pick a role and category, then work through the steps. Your draft saves as you go." />
      {(forms.data ?? []).length === 0 ? <Empty title="No projects are taking proposals right now" /> : (
        <div className="grid gap-4 lg:grid-cols-2">{forms.data!.map((f) => <FormCard key={f.id} f={f} />)}</div>
      )}
    </>
  );
}
