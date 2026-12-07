"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { IntegrityPanel } from "@/components/integrity-panel";
import { AnswerValue } from "@/components/proposal-fields";
import { Button, Card, ErrorBox, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Proposal, ProposalForm } from "@/lib/proposals";

export default function OpsProposal({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ops-proposal", id], queryFn: () => api<Proposal & { form: ProposalForm }>(`/ops/proposals/${id}`) });
  const [reason, setReason] = useState("");
  const decide = useMutation({
    mutationFn: (outcome: "accepted" | "rejected") => post(`/ops/proposals/${id}/decide`, { outcome, reason }),
    onSuccess: () => { toast.success("Decision recorded"); qc.invalidateQueries(); },
  });
  if (q.isLoading) return <Spinner />;
  const p = q.data;
  if (!p) return <ErrorBox error={q.error} />;
  return (
    <>
      <PageHeader title={`${p.expert_name}: ${p.title}`}
        subtitle={<span><Link className="text-primary hover:underline" href={`/ops/experts/${p.expert_id}`}>Expert profile</Link> · {p.project_name} · {p.role}{p.category ? ` · ${p.category}` : ""} · form v{p.form_version} · submitted {dateTime(p.submitted_at)}</span>}
        actions={<StatusBadge status={p.status} />} />
      <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
        <Card className="space-y-4">
          {p.form.sections.map((s) => (
            <div key={s.id}>
              <h3 className="font-medium">{s.title}</h3>
              <dl className="mt-1 space-y-2 text-sm">{s.fields.map((f) => (
                <div key={f.id}><dt className="text-muted">{f.label}{p.prefilled.includes(f.id) && " (prefilled from profile)"}</dt><dd className="whitespace-pre-wrap"><AnswerValue f={f} v={p.answers[f.id]} files={p.files} /></dd></div>
              ))}</dl>
            </div>
          ))}
        </Card>
        <Card className="space-y-3 self-start">
          <h2 className="font-semibold">Decision</h2>
          <p className="text-xs text-muted">Accepting records the decision only. It doesn&apos;t pass an assessment, award a qualification or assign the expert.</p>
          {p.decision_reason && <p className="text-sm">{p.decision_reason}</p>}
          {p.status === "submitted" && (
            <>
              <Textarea rows={3} aria-label="Reason for the expert" placeholder="Reason for the expert (required to reject)" value={reason} onChange={(e) => setReason(e.target.value)} />
              <div className="flex gap-2">
                <Button size="sm" variant="success" loading={decide.isPending && decide.variables === "accepted"} onClick={() => decide.mutate("accepted")}>Accept</Button>
                <Button size="sm" variant="danger" disabled={reason.trim().length < 10} loading={decide.isPending && decide.variables === "rejected"} onClick={() => decide.mutate("rejected")}>Reject</Button>
              </div>
            </>
          )}
          <ErrorBox error={decide.error} />
        </Card>
      </div>
      <div className="mt-6"><IntegrityPanel subjectType="proposal" subjectId={p.id} /></div>
    </>
  );
}
