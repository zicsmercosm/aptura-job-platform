"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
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
      {f.instructions && <p className="whitespace-pre-wrap text-sm">{f.instructions}</p>}
      <div className="grid gap-3 sm:grid-cols-2">
        <label className="text-sm">Role
          <Select value={role} onChange={(e) => setRole(e.target.value)}>
            {f.roles.map((r) => <option key={r.id} value={r.id}>{r.label}{r.eligible === false ? " (qualification needed)" : ""}</option>)}
          </Select>
        </label>
        {f.categories.length > 0 && (
          <label className="text-sm">Category
            <Select value={category} onChange={(e) => setCategory(e.target.value)}>
              {f.categories.map((c) => <option key={c.id} value={c.id} disabled={c.full}>{c.label}{c.full ? " (full)" : ""}</option>)}
            </Select>
          </label>
        )}
      </div>
      {chosen?.missing && chosen.missing.length > 0 && <p className="text-sm text-warning">{chosen.missing.join(" ")}</p>}
      <ErrorBox error={start.error} />
      <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>Start or resume proposal</Button>
    </Card>
  );
}

export default function MyProposals() {
  const forms = useQuery({ queryKey: ["proposal-forms"], queryFn: () => api<ProposalForm[]>("/me/proposal-forms") });
  const mine = useQuery({ queryKey: ["my-proposals"], queryFn: () => api<Proposal[]>("/me/proposals") });
  if (forms.isLoading || mine.isLoading) return <Spinner />;
  const open = (mine.data ?? []).filter((p) => ["draft", "submitted"].includes(p.status)).length;
  return (
    <>
      <PageHeader title="Project proposals" subtitle="Propose work for a specific project. This is separate from qualification tests and from task work: an accepted proposal doesn't count as passing an assessment." />
      <ErrorBox error={forms.error || mine.error} />
      <h2 className="mb-2 mt-2 font-semibold">Your proposals <Badge>{open} open</Badge></h2>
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
      <h2 className="mb-2 font-semibold">Open for proposals</h2>
      {(forms.data ?? []).length === 0 ? <Empty title="No projects are taking proposals right now" /> : (
        <div className="grid gap-4 lg:grid-cols-2">{forms.data!.map((f) => <FormCard key={f.id} f={f} />)}</div>
      )}
    </>
  );
}
