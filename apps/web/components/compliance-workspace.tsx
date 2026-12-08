"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Lock, Sparkles } from "lucide-react";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, ErrorBox, Field, FindingList, Input, Modal, PageSkeleton, SectionHeader, StatusBadge, Textarea } from "@/components/ui";
import { ApiError, api, post, put, type Finding } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Template = { id: string; key: string; version: number; title: string; summary: string; explanation: string;
  rules: Record<string, boolean>; rule_labels: Record<string, string>; declarations: { id: string; text: string }[];
  applies_to: string[]; recommended_for: string[]; status: string; project_id: string | null; recommended: boolean };
type Preview = {
  revision: string;
  check: { outcome: string; findings: Finding[] };
  rules: Record<string, boolean>; rule_labels: Record<string, string>; declarations: { id: string; text: string }[];
  applies_to: { key: string; label: string }[];
  expert_preview: { sections: { title: string; text: string; locked: boolean }[]; declarations: string[]; workflows: string[] };
  impact: { next_version: number; new_or_changed_declarations: string[]; removed_declarations: string[]; active_memberships: number;
    published_proposal_forms: number; reacknowledge: boolean; history: string;
    by_workflow?: { workflow: string; label: string; new_or_changed: string[]; removed: string[] }[] };
};
type Request = { id: string; title: string; rationale: string; rules: Record<string, boolean>; declarations: { id: string; text: string }[];
  applies_to: string[]; ai_drafted: boolean; status: string; requested_by: string | null; reviewed_by: string | null; review_note: string | null;
  created_at: string; project_name?: string | null };
type Version = { id: string; version: number; rules: Record<string, boolean>; declarations: { id: string; text: string }[]; notes: string;
  applies_to: string[]; acknowledged_by: number; published_at: string | null; created_at: string | null };
export type Workspace = {
  project: { id: string; name: string }; can_manage_templates: boolean;
  workflows: { key: string; label: string }[];
  platform: { id: string; version: string; title: string; text: string; declaration: string | null; locked: boolean }[];
  templates: Template[];
  current: (Version & { templates: string[]; template_ids: string[] }) | null;
  history: Version[];
  draft: { id: string; template_ids: string[]; applies_to: string[]; notes: string; preview: Preview } | null;
  requests: Request[];
  missing: string[];
};

const key = (projectId: string) => ["compliance-workspace", projectId];

function Workflows({ all, value, onChange, idPrefix }: { all: { key: string; label: string }[]; value: string[]; onChange: (v: string[]) => void; idPrefix: string }) {
  return (
    <fieldset className="flex flex-wrap gap-x-4 gap-y-1.5">
      <legend className="sr-only">Applies to</legend>
      {all.map((w) => (
        <label key={w.key} htmlFor={`${idPrefix}-${w.key}`} className="flex items-center gap-1.5 text-sm">
          <input id={`${idPrefix}-${w.key}`} type="checkbox" checked={value.includes(w.key)}
            onChange={(e) => onChange(e.target.checked ? [...value, w.key] : value.filter((x) => x !== w.key))} />{w.label}
        </label>
      ))}
    </fieldset>
  );
}

function PreviewPanel({ p }: { p: Preview }) {
  return (
    <div className="space-y-3" data-testid="policy-preview">
      <div className="flex flex-wrap items-center gap-2 text-sm">
        <span className="font-medium">Check:</span><StatusBadge status={p.check.outcome} />
        <span className="text-muted">Publishing creates version {p.impact.next_version}.</span>
      </div>
      {p.check.findings.length > 0 && <FindingList findings={p.check.findings} />}
      <div className="rounded-lg border border-border p-3 text-sm">
        <p className="font-medium">What experts will see</p>
        <ul className="mt-2 space-y-1.5">
          {p.expert_preview.sections.map((s) => (
            <li key={s.title}>{s.locked && <Lock className="mr-1 inline size-3 text-muted" aria-label="Platform safeguard" />}<span className="font-medium">{s.title}:</span> {s.text}</li>
          ))}
        </ul>
        {p.expert_preview.declarations.length > 0 && <>
          <p className="mt-3 font-medium">Declarations they confirm</p>
          <ul className="mt-1 list-disc space-y-1 pl-5">{p.expert_preview.declarations.map((d) => <li key={d}>{d}</li>)}</ul>
        </>}
        <p className="mt-3 text-xs text-muted">Applies to: {p.expert_preview.workflows.join(", ")}</p>
      </div>
      <Callout tone={p.impact.reacknowledge ? "warning" : "neutral"} title="Impact">
        <ul className="list-disc space-y-0.5 pl-5 text-sm">
          <li>{p.impact.active_memberships} active member{p.impact.active_memberships === 1 ? "" : "s"}{p.impact.reacknowledge ? " will be asked to confirm the new or changed declarations" : ""}.</li>
          <li>{p.impact.published_proposal_forms} published proposal form{p.impact.published_proposal_forms === 1 ? "" : "s"} use the project policy for new submissions.</li>
          {(p.impact.by_workflow ?? []).map((c) => (
            <li key={c.workflow} data-testid="impact-workflow">{c.label}:{c.new_or_changed.length > 0 ? ` newly asked or changed ${c.new_or_changed.join(", ")}` : ""}{c.new_or_changed.length > 0 && c.removed.length > 0 ? ";" : ""}{c.removed.length > 0 ? ` no longer asked ${c.removed.join(", ")}` : ""}</li>
          ))}
          <li>{p.impact.history}</li>
        </ul>
      </Callout>
    </div>
  );
}

function Builder({ ws }: { ws: Workspace }) {
  const qc = useQueryClient();
  const [chosen, setChosen] = useState<string[]>(
    (ws.draft?.template_ids ?? ws.current?.template_ids ?? []).filter((id) => ws.templates.some((t) => t.id === id)));
  const [applies, setApplies] = useState<string[]>(ws.draft?.applies_to ?? ws.current?.applies_to ?? ws.workflows.map((w) => w.key));
  const [notes, setNotes] = useState(ws.draft?.notes ?? "");
  const [confirming, setConfirming] = useState(false);
  const refresh = () => qc.invalidateQueries({ queryKey: key(ws.project.id) });
  const save = useMutation({
    mutationFn: () => put<{ id: string; preview: Preview }>(`/ops/projects/${ws.project.id}/compliance/draft`, { template_ids: chosen, applies_to: applies, notes }),
    onSuccess: () => { refresh(); toast.success("Draft saved. Nothing applies until you publish."); },
  });
  const publish = useMutation({
    // The revision binds the publish to the preview on screen: if someone saved the draft since, the server refuses.
    mutationFn: (d: { id: string; revision: string }) => post(`/ops/projects/${ws.project.id}/compliance/draft/${d.id}/publish`, { revision: d.revision }),
    onSuccess: () => { setConfirming(false); refresh(); toast.success("Policy published"); },
    onError: (e) => { toast.error((e as Error).message); if (e instanceof ApiError && e.status === 409) refresh(); },
  });
  const discard = useMutation({
    mutationFn: (draftId: string) => post(`/ops/projects/${ws.project.id}/compliance/draft/${draftId}/discard`),
    onSuccess: () => { refresh(); toast.success("Draft discarded"); },
  });
  const draft = ws.draft;
  return (
    <Card className="space-y-4">
      <SectionHeader title="Configure this project" description="Choose approved templates. Each explains what it does; they can only add rules to the platform safeguards." />
      <ul className="space-y-2">
        {ws.templates.map((t) => (
          <li key={t.id} className="rounded-lg border border-border p-3">
            <label htmlFor={`tpl-${t.id}`} className="flex items-start gap-2.5">
              <input id={`tpl-${t.id}`} type="checkbox" className="mt-1" checked={chosen.includes(t.id)}
                onChange={(e) => setChosen(e.target.checked ? [...chosen, t.id] : chosen.filter((x) => x !== t.id))} />
              <span className="min-w-0 text-sm">
                <span className="flex flex-wrap items-center gap-1.5 font-medium">{t.title} <Badge>v{t.version}</Badge>
                  {t.recommended && <Badge tone="info">Recommended for this project</Badge>}
                  {t.project_id && <Badge tone="warning">Approved for this project only</Badge>}</span>
                <span className="mt-0.5 block">{t.summary}</span>
                {t.explanation && <span className="mt-0.5 block text-xs text-muted">{t.explanation}</span>}
                <span className="mt-1 block text-xs text-muted">Usually applies to: {t.applies_to.join(", ")}
                  {Object.keys(t.rules).length > 0 && <> · Rules: {Object.keys(t.rules).map((r) => t.rule_labels[r] ?? r).join(", ")}</>}</span>
              </span>
            </label>
          </li>
        ))}
      </ul>
      <Field label="Applies to"><Workflows all={ws.workflows} value={applies} onChange={setApplies} idPrefix="draft-wf" /></Field>
      <Field label="Notes for the record" htmlFor="draft-notes"><Textarea id="draft-notes" rows={2} value={notes} onChange={(e) => setNotes(e.target.value)} placeholder="Why this configuration (e.g. the client's request)" /></Field>
      <ErrorBox error={save.error} />
      <div className="flex flex-wrap gap-2">
        <Button variant="secondary" loading={save.isPending} disabled={!applies.length} onClick={() => save.mutate()}>Save draft and preview</Button>
        {draft && <Button onClick={() => setConfirming(true)} disabled={draft.preview.check.outcome === "blocked"}>Publish version {draft.preview.impact.next_version}</Button>}
        {draft && <Button variant="ghost" loading={discard.isPending} onClick={() => discard.mutate(draft.id)}>Discard draft</Button>}
      </div>
      {draft && <PreviewPanel p={draft.preview} />}
      <Modal open={confirming} onClose={() => setConfirming(false)} title={`Publish ${ws.project.name} policy v${draft?.preview.impact.next_version ?? ""}?`}>
        {draft && <div className="space-y-4"><PreviewPanel p={draft.preview} /><ErrorBox error={publish.error} />
          <div className="flex justify-end gap-2"><Button variant="secondary" onClick={() => setConfirming(false)}>Cancel</Button>
            <Button loading={publish.isPending} onClick={() => publish.mutate({ id: draft.id, revision: draft.preview.revision })}>Publish</Button></div></div>}
      </Modal>
    </Card>
  );
}

export type RequestPrefill = { title: string; rationale: string; text: string; ai: boolean } | null;

function CustomRequest({ ws, prefill }: { ws: Workspace; prefill: RequestPrefill }) {
  const qc = useQueryClient();
  const [title, setTitle] = useState("");
  const [rationale, setRationale] = useState("");
  const [declId, setDeclId] = useState("");
  const [declText, setDeclText] = useState("");
  const [applies, setApplies] = useState<string[]>(["onboarding"]);
  const [ai, setAi] = useState(false);
  useEffect(() => {
    if (!prefill) return;
    setTitle(prefill.title); setRationale(prefill.rationale); setDeclText(prefill.text); setAi(prefill.ai);
    setDeclId(prefill.title.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 40) || "custom_statement");
  }, [prefill]);
  const create = useMutation({
    mutationFn: () => post(`/ops/projects/${ws.project.id}/compliance/requests`, {
      title, rationale, applies_to: applies, ai_drafted: ai, declarations: declText.trim() ? [{ id: declId, text: declText }] : [] }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: key(ws.project.id) }); setTitle(""); setRationale(""); setDeclId(""); setDeclText(""); setAi(false);
      toast.success("Request sent to a compliance owner"); },
  });
  const withdraw = useMutation({
    mutationFn: (id: string) => post(`/ops/projects/${ws.project.id}/compliance/requests/${id}/withdraw`),
    onSuccess: () => qc.invalidateQueries({ queryKey: key(ws.project.id) }),
  });
  return (
    <Card className="space-y-3" id="custom-request">
      <SectionHeader title="Request a custom policy" description="For wording no template covers. A compliance owner reviews it; nothing applies until it's approved and you publish it." />
      {ai && <Callout tone="info" icon={Sparkles}>Drafted from an assistant suggestion. It is reviewed like any other request.</Callout>}
      <Field label="Title" htmlFor="req-title"><Input id="req-title" value={title} onChange={(e) => setTitle(e.target.value)} /></Field>
      <Field label="Why it's needed" htmlFor="req-why"><Textarea id="req-why" rows={2} value={rationale} onChange={(e) => setRationale(e.target.value)} /></Field>
      <div className="grid gap-3 sm:grid-cols-[12rem_1fr]">
        <Field label="Declaration id" htmlFor="req-id" hint="lowercase_with_underscores"><Input id="req-id" value={declId} onChange={(e) => setDeclId(e.target.value)} /></Field>
        <Field label="Declaration text" htmlFor="req-text"><Textarea id="req-text" rows={2} value={declText} onChange={(e) => setDeclText(e.target.value)} /></Field>
      </div>
      <Field label="Applies to"><Workflows all={ws.workflows} value={applies} onChange={setApplies} idPrefix="req-wf" /></Field>
      <ErrorBox error={create.error} />
      <Button variant="secondary" loading={create.isPending} disabled={title.trim().length < 3 || rationale.trim().length < 10 || !applies.length}
        onClick={() => create.mutate()}>Send for review</Button>
      {ws.requests.length > 0 && (
        <ul className="divide-y divide-border border-t border-border text-sm">
          {ws.requests.map((r) => (
            <li key={r.id} className="flex flex-wrap items-center gap-2 py-2">
              <span className="font-medium">{r.title}</span><StatusBadge status={r.status} />{r.ai_drafted && <Badge tone="info">AI-drafted</Badge>}
              <span className="text-xs text-muted">by {r.requested_by ?? "unknown"} · {dateTime(r.created_at)}</span>
              {r.review_note && <span className="w-full text-xs text-muted">Review: {r.review_note} ({r.reviewed_by})</span>}
              {r.status === "pending" && <Button size="sm" variant="ghost" className="ml-auto" loading={withdraw.isPending} onClick={() => withdraw.mutate(r.id)}>Withdraw</Button>}
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}

export function ReviewQueue() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["compliance-review"], queryFn: () => api<{ requests: Request[]; templates: (Template & { created_by: string | null })[] }>("/ops/compliance/review") });
  const [notes, setNotes] = useState<Record<string, string>>({});
  const refresh = () => { qc.invalidateQueries({ queryKey: ["compliance-review"] }); qc.invalidateQueries({ queryKey: ["compliance-workspace"] }); };
  const review = useMutation({
    mutationFn: ({ id, approve }: { id: string; approve: boolean }) => post(`/ops/compliance/requests/${id}/review`, { approve, note: notes[id] ?? "" }),
    onSuccess: () => { refresh(); toast.success("Reviewed"); }, onError: (e) => toast.error((e as Error).message),
  });
  const status = useMutation({
    mutationFn: ({ id, s }: { id: string; s: "approved" | "retired" }) => post(`/ops/compliance/templates/${id}/status`, { status: s }),
    onSuccess: refresh, onError: (e) => toast.error((e as Error).message),
  });
  if (q.isLoading) return <PageSkeleton label="Loading review queue" rows={2} />;
  return (
    <Card className="space-y-4">
      <SectionHeader title="Compliance owner review" description="Custom requests from every project, and template versions. Someone other than the author approves." />
      <ErrorBox error={q.error} />
      {q.data?.requests.length === 0 && <p className="text-sm text-muted">No custom requests waiting.</p>}
      {q.data?.requests.map((r) => (
        <div key={r.id} className="space-y-2 rounded-lg border border-border p-3 text-sm">
          <p className="flex flex-wrap items-center gap-2 font-medium">{r.title}<Badge>{r.project_name}</Badge>{r.ai_drafted && <Badge tone="info">AI-drafted</Badge>}</p>
          <p>{r.rationale}</p>
          {r.declarations.map((d) => <p key={d.id} className="text-xs">“{d.text}” <span className="text-muted">({d.id})</span></p>)}
          {Object.keys(r.rules).length > 0 && <p className="text-xs text-muted">Rules: {Object.keys(r.rules).join(", ")}</p>}
          <Textarea aria-label={`Review note for ${r.title}`} rows={2} value={notes[r.id] ?? ""} onChange={(e) => setNotes({ ...notes, [r.id]: e.target.value })} placeholder="Note for the requester" />
          <div className="flex gap-2">
            <Button size="sm" disabled={(notes[r.id] ?? "").trim().length < 3} onClick={() => review.mutate({ id: r.id, approve: true })}>Approve for this project</Button>
            <Button size="sm" variant="secondary" disabled={(notes[r.id] ?? "").trim().length < 3} onClick={() => review.mutate({ id: r.id, approve: false })}>Reject</Button>
          </div>
        </div>
      ))}
      <ul className="divide-y divide-border border-t border-border text-sm">
        {q.data?.templates.map((t) => (
          <li key={t.id} className="flex flex-wrap items-center gap-2 py-2">
            <span className="font-medium">{t.title}</span><Badge>v{t.version}</Badge><StatusBadge status={t.status} />
            {t.project_id && <Badge tone="warning">project only</Badge>}
            {t.status === "draft" && <Button size="sm" className="ml-auto" onClick={() => status.mutate({ id: t.id, s: "approved" })}>Approve</Button>}
            {t.status === "approved" && <Button size="sm" variant="ghost" className="ml-auto" onClick={() => status.mutate({ id: t.id, s: "retired" })}>Retire</Button>}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function ComplianceWorkspace({ projectId, prefill }: { projectId: string; prefill: RequestPrefill }) {
  const q = useQuery({ queryKey: key(projectId), queryFn: () => api<Workspace>(`/ops/projects/${projectId}/compliance`) });
  if (q.isLoading) return <PageSkeleton label="Loading the compliance workspace" />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const ws = q.data;
  return (
    <div className="space-y-4" data-testid="compliance-workspace">
      {ws.missing.length > 0 && (
        <Callout tone="warning" title="Worth a look">
          <ul className="list-disc pl-5 text-sm">{ws.missing.map((m) => <li key={m}>{m}</li>)}</ul>
        </Callout>
      )}
      <Card className="space-y-2">
        <SectionHeader title="Platform safeguards" description="Mandatory on every project. Locked: no project setting can switch these off." />
        {ws.platform.map((p) => (
          <div key={p.id} className="flex gap-2 rounded-lg border border-border p-3 text-sm">
            <Lock className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
            <div><p className="font-medium">{p.title} <Badge>{p.id} v{p.version}</Badge></p><p className="mt-0.5">{p.text}</p>
              {p.declaration && <p className="mt-1 text-xs text-muted">Declaration at submission: “{p.declaration}”</p>}</div>
          </div>
        ))}
      </Card>
      <Card className="space-y-3">
        <SectionHeader title={ws.current ? `Current policy: version ${ws.current.version}` : "No project policy yet"}
          description={ws.current ? `Published ${ws.current.published_at ? dateTime(ws.current.published_at) : ""}. Applies to ${ws.current.applies_to.join(", ")}.` : "Only the platform safeguards apply."} />
        {ws.current && <>
          {ws.current.templates.length > 0 && <p className="text-sm">Templates: {ws.current.templates.join(", ")}</p>}
          {ws.current.declarations.map((d) => <p key={d.id} className="text-sm">“{d.text}”</p>)}
        </>}
        {ws.history.length > 0 && (
          <details className="text-sm">
            <summary className="cursor-pointer text-primary">Version history ({ws.history.length})</summary>
            <ul className="mt-2 space-y-1 text-xs text-muted">
              {ws.history.map((h) => <li key={h.id}>v{h.version}: {h.applies_to.join(", ")} · {h.declarations.length} declaration(s) · acknowledged by {h.acknowledged_by} · {h.published_at ? dateTime(h.published_at) : "legacy"}</li>)}
            </ul>
          </details>
        )}
      </Card>
      <Builder key={ws.draft?.id ?? "new"} ws={ws} />
      <CustomRequest ws={ws} prefill={prefill} />
    </div>
  );
}
