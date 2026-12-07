"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Upload } from "lucide-react";
import { AiOriginBadge } from "@/components/ai";
import { use, useEffect, useState } from "react";
import { normaliseQ, QuestionEditor, toPayload, type EditQ } from "@/components/question-editor";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, PageHeader, PageSkeleton, SectionHeader, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";

type Pilot = { id: string; expert_name: string; status: string; clarity_rating: number | null; difficulty_rating: number | null; feedback: string | null };
type Version = {
  id: string; version: number; status: string; question_count: number; passing_score: number; max_attempts: number; validity_days: number;
  time_limit_minutes: number | null; auto_decide: boolean; instructions: string; deliverables: string[];
  policy: { permitted_tools?: string; confidentiality?: string; adjustments?: string }; questions: EditQ[];
  generation: { source: string; model?: string; prompt_version?: string; dropped_questions?: number; dropped_reasons?: string[] } | null;
  reference_files: { id: string; filename: string; size_bytes: number }[]; pilot_reviews: Pilot[];
};
type Detail = { id: string; name: string; description: string; kind: string; skill_tags: string[]; versions_full: Version[] };
type TalentRow = { id: string; full_name: string; headline: string | null };

function DraftEditor({ v, onSaved, onDirtyChange }: { v: Version; onSaved: () => void; onDirtyChange: (dirty: boolean) => void }) {
  const [formState, setForm] = useState({ instructions: v.instructions, deliverables: v.deliverables.join("\n"), passing_score: v.passing_score,
    max_attempts: v.max_attempts, validity_days: v.validity_days, time_limit_minutes: v.time_limit_minutes ?? "",
    permitted_tools: v.policy.permitted_tools ?? "", confidentiality: v.policy.confidentiality ?? "", adjustments: v.policy.adjustments ?? "" });
  const form = formState;
  const [qs, setQs] = useState<EditQ[]>(v.questions.map(normaliseQ));
  useEffect(() => setQs(v.questions.map(normaliseQ)), [v.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    // The request is built from the snapshot passed to mutate, never from the render closure, so what is sent, the
    // recorded baseline and what can be published are always the same state (even when a paused save resumes later).
    mutationFn: (snap: string) => { const { form, qs } = JSON.parse(snap) as { form: typeof formState; qs: EditQ[] }; return put(`/ops/assessment-versions/${v.id}`, {
      instructions: form.instructions, deliverables: form.deliverables.split("\n").map((d) => d.trim()).filter(Boolean),
      policy: { permitted_tools: form.permitted_tools, confidentiality: form.confidentiality, adjustments: form.adjustments },
      passing_score: Number(form.passing_score), max_attempts: Number(form.max_attempts), validity_days: Number(form.validity_days),
      time_limit_minutes: form.time_limit_minutes ? Number(form.time_limit_minutes) : null, auto_decide: v.auto_decide, questions: toPayload(qs),
    }); },
    onSuccess: (_d, snap) => { setBaseline(snap); onSaved(); },  // the state that was sent, not later edits
  });
  // Unsaved edits (or a save in flight) block publishing, so a version is never published without what's on screen.
  const snapshot = JSON.stringify({ form, qs });
  const [baseline, setBaseline] = useState(snapshot);
  useEffect(() => setBaseline(JSON.stringify({ form, qs: v.questions.map(normaliseQ) })), [v.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const dirty = snapshot !== baseline || save.isPending;
  useEffect(() => onDirtyChange(dirty), [dirty, onDirtyChange]);
  useEffect(() => () => onDirtyChange(false), [onDirtyChange]);
  return (
    <div className="space-y-4">
      <Card className="space-y-3">
        <SectionHeader as="h2" title="Instructions and rules" description="Everything here is editable until you publish." />
        <Field label="Instructions"><Textarea rows={5} value={form.instructions} onChange={(e) => setForm({ ...form, instructions: e.target.value })} /></Field>
        <Field label="Expected deliverables" hint="One per line"><Textarea rows={3} value={form.deliverables} onChange={(e) => setForm({ ...form, deliverables: e.target.value })} /></Field>
        <div className="grid gap-3 md:grid-cols-4">
          <Field label="Pass mark %"><Input type="number" value={form.passing_score} onChange={(e) => setForm({ ...form, passing_score: Number(e.target.value) })} /></Field>
          <Field label="Attempts"><Input type="number" value={form.max_attempts} onChange={(e) => setForm({ ...form, max_attempts: Number(e.target.value) })} /></Field>
          <Field label="Valid for (days)"><Input type="number" value={form.validity_days} onChange={(e) => setForm({ ...form, validity_days: Number(e.target.value) })} /></Field>
          <Field label="Time limit (min)"><Input type="number" value={form.time_limit_minutes} onChange={(e) => setForm({ ...form, time_limit_minutes: e.target.value })} /></Field>
        </div>
        <p className="border-t border-border pt-3 text-sm font-medium">Candidate rules (acknowledged before starting)</p>
        <Field label="Permitted tools"><Textarea rows={2} value={form.permitted_tools} onChange={(e) => setForm({ ...form, permitted_tools: e.target.value })} /></Field>
        <Field label="Confidentiality, ownership and permitted use of submitted work"><Textarea rows={2} value={form.confidentiality} onChange={(e) => setForm({ ...form, confidentiality: e.target.value })} /></Field>
        <Field label="Adjustments and support"><Textarea rows={2} value={form.adjustments} onChange={(e) => setForm({ ...form, adjustments: e.target.value })} /></Field>
      </Card>
      <QuestionEditor qs={qs} onChange={setQs} />
      <ErrorBox error={save.error} />
      <div className="sticky bottom-0 z-10 -mx-1 flex flex-wrap items-center gap-3 rounded-lg border border-border bg-surface/95 px-3 py-2.5 shadow-card backdrop-blur">
        <Button loading={save.isPending} onClick={() => save.mutate(snapshot)}>Save draft</Button>
        <span className="text-sm" role="status" aria-live="polite">
          {save.isPending ? <span className="text-muted">Saving…</span>
            : dirty ? <span className="text-warning">Unsaved changes</span>
            : save.isSuccess ? <span className="inline-flex items-center gap-1 text-success"><CheckCircle2 className="size-4" aria-hidden />Saved</span>
            : <span className="text-muted">No changes</span>}
        </span>
      </div>
    </div>
  );
}

export default function AssessmentDetail({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data, isLoading, error } = useQuery({ queryKey: ["assessment", id], queryFn: () => api<Detail>(`/ops/assessments/${id}`) });
  const refresh = () => { qc.invalidateQueries({ queryKey: ["assessment", id] }); qc.invalidateQueries({ queryKey: ["assessments"] }); };
  const [vIdx, setVIdx] = useState<number | null>(null);
  const [editorDirty, setEditorDirty] = useState(false);
  const [q, setQ] = useState("");
  const talent = useQuery({ queryKey: ["pilot-search", q], queryFn: () => api<TalentRow[]>(`/ops/talent?q=${encodeURIComponent(q)}`), enabled: q.length > 1 });
  const v = data ? data.versions_full[vIdx ?? data.versions_full.length - 1] : undefined;
  const publish = useMutation({ mutationFn: () => post(`/ops/assessment-versions/${v!.id}/publish`), onSuccess: refresh });
  const invite = useMutation({ mutationFn: (expert_id: string) => post(`/ops/assessment-versions/${v!.id}/pilots`, { expert_id }), onSuccess: refresh });
  const upload = useMutation({
    mutationFn: (file: File) => { const form = new FormData(); form.append("file", file); return api(`/ops/assessment-versions/${v!.id}/files`, { method: "POST", form }); },
    onSuccess: refresh,
  });
  const newDraft = useMutation({
    mutationFn: () => post(`/ops/assessments/${id}/versions?draft=true`, {
      instructions: v!.instructions, deliverables: v!.deliverables, policy: v!.policy, questions: toPayload(v!.questions.map(normaliseQ)),
      passing_score: v!.passing_score, max_attempts: v!.max_attempts, validity_days: v!.validity_days, time_limit_minutes: v!.time_limit_minutes, auto_decide: v!.auto_decide,
    }),
    onSuccess: () => { setVIdx(null); refresh(); },
  });
  if (isLoading) return <PageSkeleton label="Loading assessment" rows={2} />;
  if (!data || !v) return <ErrorBox error={error} />;
  const draft = v.status === "draft";
  return (
    <>
      <PageHeader title={data.name} subtitle={data.description}
        actions={<div className="flex items-center gap-2">
          <Select aria-label="Version" value={data.versions_full.indexOf(v)} onChange={(e) => setVIdx(Number(e.target.value))}>
            {data.versions_full.map((x, i) => <option key={x.id} value={i}>v{x.version} · {x.status}</option>)}
          </Select>
          {draft ? <Button loading={publish.isPending} disabled={editorDirty} title={editorDirty ? "Save the draft first" : undefined} onClick={() => publish.mutate()}><CheckCircle2 className="size-4" /> {editorDirty ? "Save before publishing" : "Approve and publish"}</Button>
            : !data.versions_full.some((x) => x.status === "draft") && <Button variant="secondary" loading={newDraft.isPending} onClick={() => newDraft.mutate()}>New draft version</Button>}
          <a className="text-xs text-primary hover:underline" href={`/ops/compliance?subject_type=assessment_version&subject_id=${v.id}&label=${encodeURIComponent(`${data.name} v${v.version}`)}`}>Ask compliance</a>
        </div>} />
      <ErrorBox error={publish.error ?? newDraft.error} />
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <StatusBadge status={v.status} />
        {v.generation && <AiOriginBadge origin={v.generation.source} model={v.generation.model} promptVersion={v.generation.prompt_version}
          label={v.generation.source === "ai" ? "AI draft" : "Template draft (no AI configured)"} />}
        {!!v.generation?.dropped_questions && <Badge tone="warning">{v.generation.dropped_questions} invalid AI question(s) dropped</Badge>}
        {data.skill_tags.map((t) => <Badge key={t}>{t}</Badge>)}
      </div>
      {draft && v.generation && (
        <Callout tone={v.generation.source === "ai" ? "info" : "warning"} className="mb-4" title={v.generation.source === "ai" ? "AI-generated draft: review before publishing" : "Template draft: no AI provider was configured"}>
          {v.generation.source === "ai"
            ? <>Check every question, answer key and rubric below and edit anything that is wrong. Nothing is shown to candidates until you approve and publish.{v.generation.dropped_questions ? ` ${v.generation.dropped_questions} generated question(s) failed validation and were dropped; add replacements if you need them.` : ""}
              {!!v.generation.dropped_reasons?.length && <span className="mt-1 block text-xs">Why: {v.generation.dropped_reasons.join("; ")}</span>}</>
            : <>This draft was filled from a template so the flow can be demonstrated offline. Replace the questions before publishing.</>}
        </Callout>
      )}
      {draft ? <DraftEditor key={v.id} v={v} onSaved={refresh} onDirtyChange={setEditorDirty} /> : (
        <Card className="space-y-3 text-sm">
          <p className="whitespace-pre-wrap">{v.instructions}</p>
          {v.deliverables.length > 0 && <p><span className="font-medium">Deliverables:</span> {v.deliverables.join("; ")}</p>}
          <ol className="list-decimal space-y-2 pl-5">{v.questions.map((x) => <li key={x.id}><Badge>{x.type}</Badge> {x.prompt}</li>)}</ol>
          <p className="text-muted">Published versions are immutable. Create a new draft version to change it; existing jobs keep this version.</p>
        </Card>
      )}
      <div className="mt-6 grid gap-4 md:grid-cols-2">
        <Card className="space-y-2">
          <SectionHeader as="h2" title="Reference documents" />
          {v.reference_files.length === 0 ? <p className="text-sm text-muted">None.</p> : (
            <ul className="text-sm">{v.reference_files.map((f) => <li key={f.id}><a className="text-primary underline" href={`/api/v1/assessment-files/${f.id}/download`}>{f.filename}</a> <span className="text-muted">({Math.round(f.size_bytes / 1024)} KB)</span></li>)}</ul>
          )}
          {draft && <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-primary"><Upload className="size-4" /> Add file<input type="file" className="hidden" onChange={(e) => e.target.files?.[0] && upload.mutate(e.target.files[0])} /></label>}
          <ErrorBox error={upload.error} />
        </Card>
        <Card className="space-y-2">
          <SectionHeader as="h2" title="Pilot feedback" />
          <p className="text-xs text-muted">Selected domain experts review this draft (including answer keys) and can&apos;t take this version afterwards.</p>
          {v.pilot_reviews.map((p) => (
            <div key={p.id} className="rounded-lg border border-border p-2 text-sm">
              <p className="font-medium">{p.expert_name} <StatusBadge status={p.status} /></p>
              {p.status === "submitted" && <p>Clarity {p.clarity_rating}/5 · Difficulty {p.difficulty_rating}/5 — {p.feedback}</p>}
            </div>
          ))}
          {draft && (
            <>
              <Input placeholder="Search experts to invite" value={q} onChange={(e) => setQ(e.target.value)} />
              {talent.data?.slice(0, 5).map((t) => (
                <div key={t.id} className="flex items-center justify-between text-sm"><span>{t.full_name} <span className="text-muted">{t.headline}</span></span>
                  <Button size="sm" variant="secondary" loading={invite.isPending} onClick={() => invite.mutate(t.id)}>Invite</Button></div>
              ))}
              <ErrorBox error={invite.error} />
            </>
          )}
        </Card>
      </div>
    </>
  );
}
