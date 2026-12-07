"use client";
import { useIsMutating, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, Check, CheckCircle2, CloudOff, Loader2 } from "lucide-react";
import { AnimatedProgress, SwapPanel } from "@/components/motion";
import { ProposalGuidance } from "@/components/proposal-guidance";
import { AnswerValue, ProposalField } from "@/components/proposal-fields";
import { Button, Callout, Card, DeclarationChecklist, type Declaration, ErrorBox, PageHeader, PageSkeleton, StatusBadge } from "@/components/ui";
import { cn } from "@/lib/cn";
import { ApiError, api, findingsFor, post } from "@/lib/api";
import { useDraftSave } from "@/lib/use-draft-save";
import type { Answer, FormField, Proposal, ProposalForm } from "@/lib/proposals";

const filled = (v: Answer | undefined) => (Array.isArray(v) ? v.length > 0 : v != null && String(v).trim() !== "");
const missingIn = (fields: FormField[], answers: Record<string, Answer>) => fields.filter((f) => f.required && !filled(answers[f.id]));

type Detail = Proposal & { form: ProposalForm; required_declarations: Declaration[] };

export default function ProposalRunner({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data: p, isLoading, error } = useQuery({ queryKey: ["proposal", id], queryFn: () => api<Detail>(`/me/proposals/${id}`) });
  const [answers, setAnswers] = useState<Record<string, Answer>>({});
  const [step, setStepRaw] = useState(0);
  const [dir, setDir] = useState(1);
  const [visited, setVisited] = useState<Set<number>>(() => new Set([0]));
  const setStep = (n: number) => { setDir(n >= step ? 1 : -1); setVisited((v) => new Set(v).add(n)); setStepRaw(n); };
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
  // Every upload in flight for this proposal (several fields can upload at once), not just the latest one.
  const uploading = useIsMutating({ mutationKey: ["proposal-upload", id] }) > 0;
  const withdraw = useMutation({ mutationFn: () => post(`/me/proposals/${id}/withdraw`), onSuccess: () => qc.invalidateQueries() });
  const uploadFile = useMutation({
    mutationKey: ["proposal-upload", id],
    mutationFn: ({ field, file }: { field: string; file: File }) => {
      const fd = new FormData(); fd.append("field_id", field); fd.append("file", file);
      return api<{ id: string }>(`/me/proposals/${id}/files`, { method: "POST", form: fd });
    },
    onSuccess: (f, v) => { setAnswers((a) => ({ ...a, [v.field]: f.id })); toast.success("File uploaded"); qc.invalidateQueries({ queryKey: ["proposal", id] }); },
    onError: (e) => toast.error((e as Error).message),
  });

  if (isLoading) return <PageSkeleton label="Loading proposal" rows={2} />;
  if (!p) return <ErrorBox error={error} />;
  const sections = p.form.sections;
  const review = step >= sections.length;
  const head = <PageHeader title={p.title} subtitle={`${p.project_name} · ${p.role_label ?? p.role}${p.category ? ` · ${p.category_label ?? p.category}` : ""} · form v${p.form_version}`} actions={<StatusBadge status={p.status} />} />;
  const required = sections.flatMap((s) => s.fields.filter((f) => f.required));
  const requiredDone = required.filter((f) => filled(answers[f.id])).length;

  if (!isDraft) {
    return (
      <>
        {head}
        <Card className="space-y-4">
          {p.decision_reason && <p className="rounded-lg bg-surface-2 p-3 text-sm">{p.decision_reason}</p>}
          {sections.map((s) => (
            <div key={s.id}>
              <h3 className="font-medium">{s.title}</h3>
              <dl className="mt-1 space-y-1 text-sm">{s.fields.map((f) => <div key={f.id}><dt className="text-muted">{f.label}</dt><dd className="whitespace-pre-wrap"><AnswerValue f={f} v={p.answers[f.id]} files={p.files} /></dd></div>)}</dl>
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
      <div className="grid gap-6 lg:grid-cols-[1fr_300px]">
      <div className="min-w-0">
      <div className="mb-4 space-y-1">
        <p className="text-xs text-muted" aria-live="polite">{requiredDone} of {required.length} required answers</p>
        <AnimatedProgress size="sm" value={requiredDone} max={Math.max(required.length, 1)} label="Required answers completed" />
      </div>
      {p.form.deadline_passed && <Callout className="mb-4" tone="warning" title="The deadline has passed">Your draft is kept, but it can no longer be submitted.</Callout>}
      <ol className="mb-5 flex flex-wrap items-center gap-x-1 gap-y-2 text-sm" aria-label="Steps">
        {[...sections.map((s) => s.title), "Review and confirm"].map((t, i) => {
          const current = i === step;
          const missing = i < sections.length ? missingIn(sections[i].fields, answers).length : 0;
          const complete = i < sections.length && visited.has(i) && !current && missing === 0;
          const warn = i < sections.length && visited.has(i) && !current && missing > 0;
          return (
            <li key={t} className="flex items-center gap-1">
              {i > 0 && <span className={cn("h-px w-4 sm:w-6", complete || current ? "bg-primary/40" : "bg-border")} aria-hidden />}
              <button type="button" onClick={() => setStep(i)} aria-current={current ? "step" : undefined}
                className={cn("flex items-center gap-2 rounded-full border py-1 pl-1 pr-3 transition-colors",
                  current ? "border-primary bg-primary-soft font-medium text-foreground" : "border-border bg-surface text-muted hover:border-border-strong hover:text-foreground")}>
                <span className={cn("tnum grid size-6 place-items-center rounded-full text-xs font-semibold",
                  current ? "bg-primary text-primary-foreground" : complete ? "bg-success-soft text-success" : warn ? "bg-warning-soft text-warning" : "bg-surface-3 text-muted")}>
                  {complete ? <Check className="size-3.5" aria-hidden /> : warn ? <AlertTriangle className="size-3.5" aria-hidden /> : i + 1}
                </span>
                {i + 1}. {t}
                {complete && <span className="sr-only"> (complete)</span>}{warn && <span className="sr-only"> ({missing} required missing)</span>}
              </button>
            </li>
          );
        })}
      </ol>
      {p.form.instructions && step === 0 && <Card className="mb-4 whitespace-pre-wrap text-sm">{p.form.instructions}</Card>}
      <SwapPanel id={String(step)} direction={dir}>
      {!review ? (
        <Card className="space-y-5">
          <div><h2 className="text-[15px] font-semibold">{sections[step].title}</h2>
            {sections[step].description && <p className="mt-0.5 text-sm text-muted">{sections[step].description}</p>}</div>
          {sections[step].fields.map((f) => (
            <ProposalField key={f.id} f={f} value={answers[f.id]} prefilled={p.prefilled.includes(f.id)}
              findings={findingsFor(submit.error, `answers.${f.id}`)} onChange={(v) => { setAnswers((a) => ({ ...a, [f.id]: v })); setDirty(true); }}
              files={p.files} uploading={uploadFile.isPending && uploadFile.variables?.field === f.id} onUpload={(file) => uploadFile.mutate({ field: f.id, file })} />
          ))}
        </Card>
      ) : (
        <Card className="space-y-5" aria-label="Review and confirm">
          {(() => {
            const gaps = sections.map((s, i) => ({ i, title: s.title, n: missingIn(s.fields, answers).length })).filter((g) => g.n > 0);
            return gaps.length > 0 && (
              <Callout tone="warning" title="Some required answers are missing">
                <ul className="mt-1 flex flex-wrap gap-2">{gaps.map((g) => <li key={g.i}><button type="button" className="font-medium text-foreground underline" onClick={() => setStep(g.i)}>{g.title}: {g.n} missing</button></li>)}</ul>
              </Callout>
            );
          })()}
          {sections.map((s) => (
            <div key={s.id} className="border-b border-border pb-4 last:border-0">
              <h3 className="font-medium">{s.title}</h3>
              <dl className="mt-2 space-y-2 text-sm">{s.fields.map((f) => <div key={f.id}><dt className="text-xs text-muted">{f.label}{f.required && " *"}</dt><dd className={cn("whitespace-pre-wrap", f.required && !filled(answers[f.id]) && "font-medium text-danger")}>{f.required && !filled(answers[f.id]) ? "Missing" : <AnswerValue f={f} v={answers[f.id]} files={p.files} />}</dd></div>)}</dl>
            </div>
          ))}
          <DeclarationChecklist items={p.required_declarations} checked={declared} onChange={setDeclared} />
          <p className="text-xs text-muted">Declarations are recorded with the policy version shown. They are not consent to data processing.</p>
        </Card>
      )}
      </SwapPanel>
      <div className="mt-4"><ErrorBox error={submit.error} /></div>
      </div>
      <aside className="lg:sticky lg:top-20 lg:self-start"><ProposalGuidance form={p.form} /></aside>
      </div>
      <div className="sticky bottom-20 z-10 -mx-1 sm:bottom-0 sm:mr-28 mt-4 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface/95 px-3 py-2.5 shadow-card backdrop-blur">
        <p className="flex items-center gap-1.5 text-xs text-muted" role="status" aria-live="polite">{draft.error ? <span className="flex items-center gap-1.5 text-danger"><CloudOff className="size-3.5" aria-hidden />Draft not saved yet. <button type="button" className="font-medium underline" onClick={draft.retry}>Retry</button></span>
          : draft.saving ? <><Loader2 className="size-3.5 animate-spin" aria-hidden />Saving draft…</> : draft.savedAt ? <><CheckCircle2 className="size-3.5 text-success" aria-hidden />Draft saved {new Date(draft.savedAt).toLocaleTimeString()}</> : "Your draft saves as you type"}</p>
        <div className="flex gap-2">
          <Button variant="ghost" size="sm" loading={withdraw.isPending} onClick={() => withdraw.mutate()}>Withdraw draft</Button>
          {step > 0 && <Button variant="secondary" onClick={() => setStep(step - 1)}>Back</Button>}
          {!review ? <Button onClick={() => setStep(step + 1)}>{step === sections.length - 1 ? "Review" : "Next"}</Button>
            : <Button loading={submit.isPending} disabled={declared.length < p.required_declarations.length || !!p.form.deadline_passed || uploading} onClick={() => submit.mutate()}>Confirm and submit</Button>}
        </div>
      </div>
    </>
  );
}
