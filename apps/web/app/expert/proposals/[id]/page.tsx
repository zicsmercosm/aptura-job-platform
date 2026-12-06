"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import { answerText, ProposalField } from "@/components/proposal-fields";
import { Button, Card, DeclarationChecklist, type Declaration, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { ApiError, api, findingsFor, post } from "@/lib/api";
import { useDraftSave } from "@/lib/use-draft-save";
import type { Answer, Proposal, ProposalForm } from "@/lib/proposals";

type Detail = Proposal & { form: ProposalForm; required_declarations: Declaration[] };

export default function ProposalRunner({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data: p, isLoading, error } = useQuery({ queryKey: ["proposal", id], queryFn: () => api<Detail>(`/me/proposals/${id}`) });
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [step, setStep] = useState(0);
  const [declared, setDeclared] = useState<string[]>([]);
  const [dirty, setDirty] = useState(false);  // only edits are saved back, never the draft as loaded
  useEffect(() => { if (p) { setAnswers(p.answers); setDirty(false); } }, [p?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const isDraft = p?.status === "draft";
  // Server-side draft, saved shortly after each change; one save at a time, failures shown with a retry.
  const draft = useDraftSave(`/me/proposals/${id}/draft`, answers, isDraft, dirty, p?.draft_saved_at ?? null);
  const submit = useMutation({
    mutationFn: () => post<Proposal>(`/me/proposals/${id}/submit`, { answers, declarations: declared }),
    onSuccess: () => { toast.success("Proposal submitted"); qc.invalidateQueries(); },
    onError: (e) => {
      // Jump to the first step with a problem; the draft is kept on the server.
      if (e instanceof ApiError && p) {
        const bad = p.form.sections.findIndex((s) => s.fields.some((f) => findingsFor(e, `answers.${f.id}`).length));
        if (bad >= 0) setStep(bad);
      }
    },
  });
  const withdraw = useMutation({ mutationFn: () => post(`/me/proposals/${id}/withdraw`), onSuccess: () => qc.invalidateQueries() });

  if (isLoading) return <Spinner />;
  if (!p) return <ErrorBox error={error} />;
  const sections = p.form.sections;
  const review = step >= sections.length;
  const head = <PageHeader title={p.title} subtitle={`${p.project_name} · ${p.role}${p.category ? ` · ${p.category}` : ""} · form v${p.form_version}`} actions={<StatusBadge status={p.status} />} />;

  if (!isDraft) {
    return (
      <>
        {head}
        <Card className="space-y-4">
          {p.decision_reason && <p className="rounded-lg bg-surface-2 p-3 text-sm">{p.decision_reason}</p>}
          {sections.map((s) => (
            <div key={s.id}>
              <h3 className="font-medium">{s.title}</h3>
              <dl className="mt-1 space-y-1 text-sm">{s.fields.map((f) => <div key={f.id}><dt className="text-muted">{f.label}</dt><dd className="whitespace-pre-wrap">{answerText(f, p.answers[f.id])}</dd></div>)}</dl>
            </div>
          ))}
          {p.status === "submitted" && <Button variant="secondary" size="sm" loading={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw</Button>}
        </Card>
      </>
    );
  }

  return (
    <>
      {head}
      <ol className="mb-4 flex flex-wrap gap-2 text-sm" aria-label="Steps">
        {[...sections.map((s) => s.title), "Review and confirm"].map((t, i) => (
          <li key={t}><button type="button" onClick={() => setStep(i)} aria-current={i === step ? "step" : undefined}
            className={`rounded-full px-3 py-1 ${i === step ? "bg-primary text-primary-foreground" : "bg-surface-2"}`}>{i + 1}. {t}</button></li>
        ))}
      </ol>
      {p.form.instructions && step === 0 && <Card className="mb-4 whitespace-pre-wrap text-sm">{p.form.instructions}</Card>}
      {!review ? (
        <Card className="space-y-5">
          {sections[step].description && <p className="text-sm text-muted">{sections[step].description}</p>}
          {sections[step].fields.map((f) => (
            <ProposalField key={f.id} f={f} value={answers[f.id]} prefilled={p.prefilled.includes(f.id)}
              findings={findingsFor(submit.error, `answers.${f.id}`)} onChange={(v) => { setAnswers((a) => ({ ...a, [f.id]: v })); setDirty(true); }} />
          ))}
        </Card>
      ) : (
        <Card className="space-y-4" aria-label="Review and confirm">
          {sections.map((s) => (
            <div key={s.id}>
              <h3 className="font-medium">{s.title}</h3>
              <dl className="mt-1 space-y-1 text-sm">{s.fields.map((f) => <div key={f.id}><dt className="text-muted">{f.label}{f.required && " *"}</dt><dd className="whitespace-pre-wrap">{answerText(f, answers[f.id])}</dd></div>)}</dl>
            </div>
          ))}
          <DeclarationChecklist items={p.required_declarations} checked={declared} onChange={setDeclared} />
          <p className="text-xs text-muted">Declarations are recorded with the policy version shown. They are not consent to data processing.</p>
        </Card>
      )}
      <div className="mt-4"><ErrorBox error={submit.error} /></div>
      <div className="mt-4 flex flex-wrap items-center justify-between gap-3">
        <p className="text-sm text-muted">{draft.error ? <span className="text-danger">Draft not saved yet. <button type="button" className="underline" onClick={draft.retry}>Retry</button></span>
          : draft.saving ? "Saving draft…" : draft.savedAt ? `Draft saved ${new Date(draft.savedAt).toLocaleTimeString()}` : "Your draft saves as you type"}</p>
        <div className="flex gap-2">
          <Button variant="ghost" size="sm" loading={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw draft</Button>
          {step > 0 && <Button variant="secondary" onClick={() => setStep(step - 1)}>Back</Button>}
          {!review ? <Button onClick={() => setStep(step + 1)}>{step === sections.length - 1 ? "Review" : "Next"}</Button>
            : <Button loading={submit.isPending} disabled={declared.length < p.required_declarations.length} onClick={() => submit.mutate()}>Confirm and submit</Button>}
        </div>
      </div>
    </>
  );
}
