"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Callout, Card, Empty, ErrorBox, Field, LinkButton, PageHeader, PageSkeleton, SectionHeader, Select, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";
import { ProposalGuidance } from "@/components/proposal-guidance";
import { AnimatedProgress } from "@/components/motion";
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
      <ProposalGuidance form={f} compact />
      {f.categories.length > 0 && (
        <div>
          <p className="mb-1.5 text-xs font-medium text-muted">Category availability</p>
          <ul className="flex flex-wrap gap-1.5">{f.categories.map((c) => (
            <li key={c.id}><Badge dot tone={c.full ? "neutral" : "success"}>{c.label}: {c.full ? "full" : c.remaining != null ? `${c.remaining} of ${c.quota} places left` : "open"}</Badge></li>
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
      <p className="text-xs text-muted">You have <span className="tnum">{f.open_proposals?.used ?? 0}</span> of <span className="tnum">{f.max_open_per_expert}</span> open proposals allowed by this form (counted across all forms).</p>
      {f.my_proposal?.progress && (<div className="space-y-1">
        <p className="text-xs text-muted">{f.my_proposal.status === "submitted" ? "Submitted" : "Your draft"}: {f.my_proposal.progress.required_done} of {f.my_proposal.progress.required_total} required answers</p>
        <AnimatedProgress size="sm" value={f.my_proposal.progress.required_done} max={Math.max(f.my_proposal.progress.required_total, 1)}
          label="Draft progress" /></div>
      )}
      <ErrorBox error={start.error} />
      {f.my_proposal?.status === "submitted" ? (
        <div className="flex flex-wrap gap-2">
          <LinkButton size="sm" variant="secondary" href={`/expert/proposals/${f.my_proposal.id}`}>View submitted proposal</LinkButton>
          {!f.deadline_passed && <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>Start another proposal</Button>}
        </div>
      ) : (
        <Button size="sm" loading={start.isPending} disabled={f.deadline_passed && !f.my_proposal} onClick={() => start.mutate()}>
          {f.my_proposal ? "Resume draft" : f.deadline_passed ? "Deadline passed" : "Start proposal"}</Button>
      )}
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
                <p className="text-sm text-muted">{p.project_name} · {p.role_label ?? p.role}{p.category ? ` · ${p.category_label ?? p.category}` : ""} · {p.submitted_at ? `submitted ${date(p.submitted_at)}` : "draft"}</p>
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
