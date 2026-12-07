"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Eye, GitBranch, Send, Workflow } from "lucide-react";
import { use, useEffect, useState } from "react";
import { toast } from "sonner";
import { InterviewBuilder } from "@/components/interview-builder";
import { SwapPanel } from "@/components/motion";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, Modal, PageHeader, PageSkeleton, Select, TabBar, TagInput, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import { date } from "@/lib/format";
import { toVersionBody, type InterviewDefinition, type InterviewVersion, type VersionBody } from "@/lib/interviews";
import { useProjects } from "@/lib/ops-queries";
import type { Job } from "@/lib/types";

type Preview = { name: string; description: string; version: number; instructions: string; answer_formats: string[]; duration_minutes: number | null;
  max_attempts: number; invitation_expiry_days: number; adaptive: boolean; questions: { id: string; prompt: string; type: string; required: boolean; max_minutes: number | null }[]; note: string };

function PreviewModal({ versionId, onClose }: { versionId: string | null; onClose: () => void }) {
  const q = useQuery({ queryKey: ["interview-preview", versionId], enabled: !!versionId, queryFn: () => api<Preview>(`/ops/interview-versions/${versionId}/preview`) });
  const p = q.data;
  return (
    <Modal open={!!versionId} onClose={onClose} title="Candidate preview" description="Exactly what a candidate sees. No rubric, reviewer guidance or practice questions." size="lg">
      {!p ? <p className="text-sm text-muted">Loading…</p> : (
        <div className="space-y-4 text-sm" data-testid="interview-preview">
          <div><p className="text-base font-semibold">{p.name} <span className="text-muted">v{p.version}</span></p>{p.description && <p className="text-muted">{p.description}</p>}</div>
          <p className="flex flex-wrap gap-1.5"><Badge>{p.duration_minutes ? `${p.duration_minutes} minutes, timed` : "Untimed"}</Badge><Badge>{p.answer_formats.join(" or ")} answers</Badge>
            <Badge>{p.max_attempts} attempt{p.max_attempts > 1 ? "s" : ""}</Badge><Badge>Invitation valid {p.invitation_expiry_days} days</Badge>{p.adaptive && <Badge tone="info">May include follow-up questions</Badge>}</p>
          {p.instructions && <p className="whitespace-pre-line rounded-lg bg-surface-2 p-3">{p.instructions}</p>}
          <ol className="list-decimal space-y-2 pl-5">{p.questions.map((x) => <li key={x.id}>{x.prompt} {!x.required && <span className="text-muted">(optional)</span>}</li>)}</ol>
          <p className="text-xs text-muted">{p.note}</p>
        </div>
      )}
    </Modal>
  );
}

function TransitionModal({ v, open, onClose }: { v: InterviewVersion; open: boolean; onClose: () => void }) {
  const qc = useQueryClient();
  const jobs = useQuery({ queryKey: ["ops-jobs"], queryFn: () => api<Job[]>("/ops/jobs"), enabled: open });
  const { data: projects } = useProjects();
  const [jobIds, setJobIds] = useState<string[]>([]);
  const [projectIds, setProjectIds] = useState<string[]>([]);
  const [applyOpen, setApplyOpen] = useState(false);
  const [reason, setReason] = useState("");
  const run = useMutation({
    mutationFn: () => post<{ changed: unknown[]; requirements_added: number; assigned_unchanged: number }>(`/ops/interview-versions/${v.id}/transition`,
      { job_ids: jobIds, project_ids: projectIds, apply_to_open: applyOpen, reason }),
    onSuccess: (r) => { toast.success(`Updated ${r.changed.length} job(s)/project(s)`, { description: `${r.requirements_added} open application(s) or invitation(s) got the new step; ${r.assigned_unchanged} assigned expert(s) unchanged.` }); qc.invalidateQueries(); onClose(); },
  });
  const toggle = (xs: string[], set: (v: string[]) => void, id: string) => set(xs.includes(id) ? xs.filter((x) => x !== id) : [...xs, id]);
  return (
    <Modal open={open} onClose={onClose} title={`Use v${v.version} on jobs and projects`} description="An explicit, audited change. Nobody is rejected or removed automatically." size="lg">
      <div className="space-y-4 text-sm">
        <div className="grid gap-4 md:grid-cols-2">
          <fieldset className="space-y-1"><legend className="mb-1 font-medium">Jobs</legend>
            <div className="max-h-48 space-y-1 overflow-y-auto">{(jobs.data ?? []).filter((j) => j.status !== "closed").map((j) => (
              <label key={j.id} className="flex items-center gap-2"><input type="checkbox" checked={jobIds.includes(j.id)} onChange={() => toggle(jobIds, setJobIds, j.id)} />{j.title}</label>))}</div>
          </fieldset>
          <fieldset className="space-y-1"><legend className="mb-1 font-medium">Projects</legend>
            <div className="max-h-48 space-y-1 overflow-y-auto">{(projects ?? []).filter((p) => p.status === "open").map((p) => (
              <label key={p.id} className="flex items-center gap-2"><input type="checkbox" checked={projectIds.includes(p.id)} onChange={() => toggle(projectIds, setProjectIds, p.id)} />{p.name}</label>))}</div>
          </fieldset>
        </div>
        <label className="flex items-start gap-2"><input type="checkbox" className="mt-1" checked={applyOpen} onChange={(e) => setApplyOpen(e.target.checked)} />
          <span>Also add this step to open applications and pending invitations. They're notified; applications under review go back to the steps stage. Assigned experts aren&apos;t changed.</span></label>
        <Field label="Reason (recorded in the audit log)" htmlFor="tr-reason"><Textarea id="tr-reason" rows={2} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
        <ErrorBox error={run.error} />
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button loading={run.isPending} disabled={reason.trim().length < 10 || (!jobIds.length && !projectIds.length)} onClick={() => run.mutate()}>Apply change</Button></div>
      </div>
    </Modal>
  );
}

export default function InterviewDefinitionPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["interview-definition", id], queryFn: () => api<InterviewDefinition>(`/ops/interview-library/${id}`) });
  const d = q.data;
  const versions = [...(d?.versions ?? [])].sort((a, b) => b.version - a.version);
  const [selected, setSelected] = useState<string | null>(null);
  const v = versions.find((x) => x.id === selected) ?? versions[0];
  const [body, setBody] = useState<VersionBody | null>(null);
  const [meta, setMeta] = useState<{ name: string; description: string; domain: string; competencies: string[]; visibility: "catalogue" | "invitation" } | null>(null);
  const [changeNote, setChangeNote] = useState("");
  const [preview, setPreview] = useState<string | null>(null);
  const [transition, setTransition] = useState(false);
  // Load editor state when the selected version changes, never on a refetch (that would drop unsaved edits).
  useEffect(() => { if (v) setBody(toVersionBody(v)); }, [v?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (d) setMeta({ name: d.name, description: d.description, domain: d.domain ?? "", competencies: d.competencies, visibility: d.visibility }); }, [d?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  const refresh = () => qc.invalidateQueries({ queryKey: ["interview-definition", id] });
  const saveMeta = useMutation({ mutationFn: () => put(`/ops/interview-library/${id}`, { ...meta, domain: meta!.domain || null }), onSuccess: () => { toast.success("Details saved"); refresh(); } });
  const saveDraft = useMutation({ mutationFn: () => put<InterviewVersion>(`/ops/interview-versions/${v!.id}`, { ...body, change_note: changeNote || body!.change_note }), onSuccess: () => { toast.success("Draft saved"); refresh(); } });
  const publish = useMutation({
    mutationFn: async () => { await put(`/ops/interview-versions/${v!.id}`, { ...body, change_note: changeNote || body!.change_note }); return post<InterviewVersion>(`/ops/interview-versions/${v!.id}/publish`, { change_note: changeNote || null }); },
    onSuccess: (n) => { toast.success(`Version ${n.version} published`); refresh(); qc.invalidateQueries({ queryKey: ["interview-library"] }); },
  });
  const newDraft = useMutation({ mutationFn: () => post<InterviewVersion>(`/ops/interview-library/${id}/drafts`), onSuccess: (n) => { setSelected(n.id); refresh(); } });
  if (q.error) return <ErrorBox error={q.error} />;
  if (q.isLoading || !meta) return <PageSkeleton label="Loading interview" rows={3} />;
  if (!d || !v || !body) return <ErrorBox error={q.error ?? new Error("Interview not found")} />;
  const isDraft = v.status === "draft";
  return (
    <>
      <PageHeader eyebrow="Interview library" title={d.name}
        subtitle={<span className="flex flex-wrap items-center gap-2"><Badge tone={d.visibility === "catalogue" ? "info" : "neutral"}>{d.visibility === "catalogue" ? "Catalogue" : "Invitation only"}</Badge>{d.domain}</span>}
        actions={<>
          <Button variant="secondary" size="sm" onClick={() => setPreview(v.id)}><Eye className="size-4" aria-hidden />Preview</Button>
          {!d.has_draft && <Button variant="secondary" size="sm" loading={newDraft.isPending} onClick={() => newDraft.mutate()}><GitBranch className="size-4" aria-hidden />New draft version</Button>}
          {v.status === "published" && <Button size="sm" onClick={() => setTransition(true)}><Workflow className="size-4" aria-hidden />Use on jobs/projects</Button>}
        </>} />
      <Card className="mb-6 space-y-3">
        <div className="grid gap-3 sm:grid-cols-[1fr_200px_220px]">
          <Field label="Name" htmlFor="m-name"><Input id="m-name" value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></Field>
          <Field label="Domain" htmlFor="m-dom"><Input id="m-dom" value={meta.domain} onChange={(e) => setMeta({ ...meta, domain: e.target.value })} /></Field>
          <Field label="Who can start it" htmlFor="m-vis"><Select id="m-vis" value={meta.visibility} onChange={(e) => setMeta({ ...meta, visibility: e.target.value as "catalogue" | "invitation" })}>
            <option value="invitation">Invitation only</option><option value="catalogue">Catalogue</option></Select></Field>
        </div>
        <Field label="Competencies" htmlFor="m-comp"><TagInput id="m-comp" value={meta.competencies} onChange={(competencies) => setMeta({ ...meta, competencies })} /></Field>
        <Field label="Description" htmlFor="m-desc"><Textarea id="m-desc" rows={2} value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} /></Field>
        <div className="flex justify-end"><Button size="sm" variant="secondary" loading={saveMeta.isPending} onClick={() => saveMeta.mutate()}>Save details</Button></div>
        <ErrorBox error={saveMeta.error} />
      </Card>
      <TabBar label="Versions" value={v.id} onChange={setSelected} layoutId="iv-version"
        items={versions.map((x) => ({ value: x.id, label: <span className="inline-flex items-center gap-1.5">v{x.version} <Badge tone={x.status === "published" ? "success" : x.status === "draft" ? "warning" : "neutral"}>{x.status}</Badge></span> }))} />
      <SwapPanel id={v.id} className="mt-5 space-y-4">
        {v.used_by && (
          <p className="text-sm text-muted">Used by {v.used_by.jobs.length} job(s){v.used_by.jobs.length ? ` (${v.used_by.jobs.map((j) => j.name).join(", ")})` : ""}, {v.used_by.projects.length} project(s){v.used_by.projects.length ? ` (${v.used_by.projects.map((p) => p.name).join(", ")})` : ""} · {v.used_by.sessions} session(s)
            {v.published_at && ` · published ${date(v.published_at)}`}{v.change_note && ` · “${v.change_note}”`}</p>
        )}
        {!isDraft && <Callout tone="info" title="This version is read-only">Published versions never change, so earlier passes keep meaning the same thing. Create a new draft to edit.</Callout>}
        {isDraft && v.publication_problems.length > 0 && <Callout tone="warning" title="Before publishing"><ul className="list-disc pl-5">{v.publication_problems.map((p) => <li key={p}>{p}</li>)}</ul></Callout>}
        <Card><InterviewBuilder v={body} onChange={setBody} competencies={meta.competencies} disabled={!isDraft} /></Card>
        {isDraft && (
          <Card className="space-y-3">
            {v.version > 1 && <Field label="What changed in this version" htmlFor="cn" hint="Required to publish a new version. Experts who passed an older version need this one where a job asks for it."><Input id="cn" value={changeNote} onChange={(e) => setChangeNote(e.target.value)} /></Field>}
            <ErrorBox error={saveDraft.error || publish.error} />
            <div className="flex justify-end gap-2">
              <Button variant="secondary" loading={saveDraft.isPending} onClick={() => saveDraft.mutate()}>Save draft</Button>
              <Button loading={publish.isPending} onClick={() => publish.mutate()}><Send className="size-4" aria-hidden />Publish v{v.version}</Button>
            </div>
          </Card>
        )}
      </SwapPanel>
      <PreviewModal versionId={preview} onClose={() => setPreview(null)} />
      {v.status === "published" && <TransitionModal v={v} open={transition} onClose={() => setTransition(false)} />}
    </>
  );
}
