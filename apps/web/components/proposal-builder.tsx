"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { AssessmentPicker } from "@/components/assessment-picker";
import { Badge, Button, Card, Empty, ErrorBox, Field, FindingList, Input, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { FIELD_TYPES, FILE_TYPES, PREFILLS, type Category, type FieldType, type FileType, type FormField, type Guidance, type ProposalForm, type Role, type Section } from "@/lib/proposals";

type FormBody = Pick<ProposalForm, "title" | "instructions" | "sections" | "categories" | "max_open_per_expert"> & {
  roles: Role[]; policy: { rules: Record<string, boolean>; declarations: { id: string; text: string }[] }; guidance: Guidance;
};

const lines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

/** Ops-written guidance shown beside every step of the form (and given to the help assistant as approved text). */
function GuidanceEditor({ g, onChange }: { g: Guidance; onChange: (g: Guidance) => void }) {
  const ex = g.examples ?? [];
  return (
    <div className="space-y-3 rounded-xl border border-border p-3" data-testid="guidance-editor">
      <h3 className="font-semibold">Guidance for experts</h3>
      <Field label="Purpose" htmlFor="g-purpose"><Textarea id="g-purpose" rows={2} value={g.purpose ?? ""} onChange={(e) => onChange({ ...g, purpose: e.target.value })} /></Field>
      <div className="grid gap-3 md:grid-cols-2">
        <Field label="Deliverables (one per line)" htmlFor="g-deliv"><Textarea id="g-deliv" rows={3} defaultValue={(g.deliverables ?? []).join("\n")} onBlur={(e) => onChange({ ...g, deliverables: lines(e.target.value) })} /></Field>
        <Field label="Submission requirements (one per line)" htmlFor="g-req"><Textarea id="g-req" rows={3} defaultValue={(g.submission_requirements ?? []).join("\n")} onBlur={(e) => onChange({ ...g, submission_requirements: lines(e.target.value) })} /></Field>
      </div>
      <div className="grid gap-3 md:grid-cols-[1fr_200px]">
        <Field label="Permitted tools" htmlFor="g-tools"><Input id="g-tools" value={g.permitted_tools ?? ""} onChange={(e) => onChange({ ...g, permitted_tools: e.target.value })} /></Field>
        <Field label="Deadline" htmlFor="g-deadline"><Input id="g-deadline" type="date" value={g.deadline ?? ""} onChange={(e) => onChange({ ...g, deadline: e.target.value || null })} /></Field>
      </div>
      <div className="space-y-2">
        <p className="text-sm font-medium">Approved examples <span className="font-normal text-muted">(general, never a model answer; up to 5)</span></p>
        {ex.map((x, i) => (
          <div key={i} className="space-y-1.5 rounded-lg border border-border p-2">
            <div className="flex gap-2"><Input aria-label="Example title" value={x.title} onChange={(e) => onChange({ ...g, examples: ex.map((y, j) => (j === i ? { ...y, title: e.target.value } : y)) })} />
              <Button variant="ghost" size="sm" onClick={() => onChange({ ...g, examples: ex.filter((_, j) => j !== i) })}>Remove</Button></div>
            <Textarea aria-label="Example text" rows={3} value={x.body} onChange={(e) => onChange({ ...g, examples: ex.map((y, j) => (j === i ? { ...y, body: e.target.value } : y)) })} />
          </div>
        ))}
        {ex.length < 5 && <Button variant="secondary" size="sm" onClick={() => onChange({ ...g, examples: [...ex, { title: "Example", body: "" }] })}>Add example</Button>}
      </div>
    </div>
  );
}

const slug = (s: string, fallback: string) => (s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "x$1").slice(0, 40) || fallback);

const STARTER: FormBody = {
  title: "Project proposal", instructions: "", max_open_per_expert: 2,
  sections: [
    { id: "about", title: "About you", fields: [{ id: "name", type: "short_text", label: "Your name", required: true, prefill: "full_name" }] },
    { id: "proposal", title: "Your proposal", fields: [{ id: "outline", type: "long_text", label: "Outline", required: true, max_words: 400 }] },
  ],
  roles: [{ id: "writer", label: "Writer", required_assessment_version_ids: [] }],
  categories: [], policy: { rules: {}, declarations: [] }, guidance: {},
};

function toBody(f: ProposalForm): FormBody {
  return {
    title: f.title, instructions: f.instructions, sections: f.sections, categories: f.categories, max_open_per_expert: f.max_open_per_expert,
    roles: f.roles.map((r) => ({ id: r.id, label: r.label, required_assessment_version_ids: r.required_assessment_version_ids ?? [] })),
    policy: { rules: f.policy?.rules ?? {}, declarations: f.policy?.declarations ?? [] }, guidance: f.guidance ?? {},
  };
}

function FieldEditor({ f, onChange, onRemove }: { f: FormField; onChange: (f: FormField) => void; onRemove: () => void }) {
  const select = f.type === "single_select" || f.type === "multi_select";
  const text = f.type === "short_text" || f.type === "long_text";
  const prefills = PREFILLS.filter((p) => p.types.includes(f.type));
  return (
    <div className="space-y-2 rounded-lg border border-border p-3">
      <div className="grid gap-2 sm:grid-cols-[1fr_160px_auto]">
        <Input aria-label="Field label" value={f.label} onChange={(e) => onChange({ ...f, label: e.target.value })} />
        <Select aria-label="Field type" value={f.type} onChange={(e) => {
          const type = e.target.value as FieldType;
          onChange({ ...f, type, options: type.endsWith("select") ? (f.options?.length ? f.options : [{ id: "a", text: "Option A" }, { id: "b", text: "Option B" }]) : [],
            min: type === "numeric" ? f.min : null, max: type === "numeric" ? f.max : null,
            max_words: type.endsWith("text") ? f.max_words : null, allowed_types: type === "file" ? (f.allowed_types?.length ? f.allowed_types : ["pdf"]) : [], prefill: PREFILLS.find((p) => p.value === f.prefill)?.types.includes(type) ? f.prefill : null });
        }}>{FIELD_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</Select>
        <Button variant="ghost" size="sm" onClick={onRemove}>Remove</Button>
      </div>
      <div className="flex flex-wrap items-center gap-4 text-sm">
        <label className="flex items-center gap-2"><input type="checkbox" checked={!!f.required} onChange={(e) => onChange({ ...f, required: e.target.checked })} /> Required</label>
        {prefills.length > 0 && (
          <label className="flex items-center gap-2">Prefill from profile
            <Select aria-label="Prefill" value={f.prefill ?? ""} onChange={(e) => onChange({ ...f, prefill: (e.target.value || null) as FormField["prefill"] })}>
              <option value="">None</option>{prefills.map((p) => <option key={p.value} value={p.value}>{p.label}</option>)}
            </Select>
          </label>
        )}
        {text && <label className="flex items-center gap-2">Word limit <Input aria-label="Word limit" className="w-24" type="number" min={10} value={f.max_words ?? ""} onChange={(e) => onChange({ ...f, max_words: e.target.value ? Number(e.target.value) : null })} /></label>}
        {f.type === "file" && (
          <fieldset className="flex flex-wrap items-center gap-2"><legend className="sr-only">Accepted file types</legend>Accepts
            {FILE_TYPES.map((t) => (
              <label key={t} className="flex items-center gap-1 text-xs uppercase"><input type="checkbox" checked={(f.allowed_types ?? []).includes(t)}
                onChange={(e) => onChange({ ...f, allowed_types: e.target.checked ? [...(f.allowed_types ?? []), t] : (f.allowed_types ?? []).filter((x: FileType) => x !== t) })} />{t}</label>
            ))}
          </fieldset>
        )}
        {f.type === "numeric" && (
          <>
            <label className="flex items-center gap-2">Min <Input aria-label="Minimum" className="w-24" type="number" value={f.min ?? ""} onChange={(e) => onChange({ ...f, min: e.target.value === "" ? null : Number(e.target.value) })} /></label>
            <label className="flex items-center gap-2">Max <Input aria-label="Maximum" className="w-24" type="number" value={f.max ?? ""} onChange={(e) => onChange({ ...f, max: e.target.value === "" ? null : Number(e.target.value) })} /></label>
          </>
        )}
      </div>
      <Input aria-label="Help text" placeholder="Help text (optional)" value={f.help ?? ""} onChange={(e) => onChange({ ...f, help: e.target.value })} />
      {select && (
        <OptionsEditor options={f.options ?? []} onChange={(options) => onChange({ ...f, options })} />
      )}
    </div>
  );
}

function FormEditor({ projectId, form, onDone }: { projectId: string; form: ProposalForm | null; onDone: () => void }) {
  const [b, setB] = useState<FormBody>(form ? toBody(form) : STARTER);
  const qc = useQueryClient();
  const save = useMutation({
    mutationFn: () => (form ? put<ProposalForm>(`/ops/proposal-forms/${form.id}`, b) : post<ProposalForm>(`/ops/projects/${projectId}/proposal-forms`, b)),
    onSuccess: () => { toast.success("Draft saved"); qc.invalidateQueries({ queryKey: ["proposal-forms", projectId] }); onDone(); },
  });
  const setSection = (i: number, s: Section) => setB({ ...b, sections: b.sections.map((x, j) => (j === i ? s : x)) });
  const allIds = () => new Set(b.sections.flatMap((s) => s.fields.map((f) => f.id)));
  const newStepId = () => { let n = b.sections.length + 1; while (b.sections.some((s) => s.id === `step_${n}`)) n++; return `step_${n}`; };
  const newFieldId = () => { let n = allIds().size + 1; while (allIds().has(`field_${n}`)) n++; return `field_${n}`; };
  return (
    <Card className="space-y-5">
      <div className="grid gap-3 md:grid-cols-[1fr_200px]">
        <Field label="Title" htmlFor="ftitle"><Input id="ftitle" value={b.title} onChange={(e) => setB({ ...b, title: e.target.value })} /></Field>
        <Field label="Open proposals per expert" htmlFor="fopen"><Input id="fopen" type="number" min={1} max={5} value={b.max_open_per_expert} onChange={(e) => setB({ ...b, max_open_per_expert: Number(e.target.value) })} /></Field>
      </div>
      <Field label="Instructions" htmlFor="finstr"><Textarea id="finstr" rows={3} value={b.instructions} onChange={(e) => setB({ ...b, instructions: e.target.value })} /></Field>
      <GuidanceEditor g={b.guidance} onChange={(guidance) => setB({ ...b, guidance })} />

      <div className="space-y-3">
        <h3 className="font-semibold">Steps</h3>
        {b.sections.map((s, i) => (
          <div key={s.id} className="space-y-2 rounded-xl border border-border p-3">
            <div className="flex gap-2">
              <Input aria-label="Step title" value={s.title} onChange={(e) => setSection(i, { ...s, title: e.target.value })} />
              <Button variant="ghost" size="sm" disabled={b.sections.length === 1} onClick={() => setB({ ...b, sections: b.sections.filter((_, j) => j !== i) })}>Remove step</Button>
            </div>
            {s.fields.map((f, k) => (
              <FieldEditor key={f.id} f={f} onChange={(nf) => setSection(i, { ...s, fields: s.fields.map((x, j) => (j === k ? nf : x)) })}
                onRemove={() => setSection(i, { ...s, fields: s.fields.filter((_, j) => j !== k) })} />
            ))}
            <Button variant="secondary" size="sm" onClick={() => setSection(i, { ...s, fields: [...s.fields, { id: newFieldId(), type: "short_text", label: "New question" }] })}>Add question</Button>
          </div>
        ))}
        <Button variant="secondary" size="sm" onClick={() => setB({ ...b, sections: [...b.sections, { id: newStepId(), title: "New step", fields: [{ id: newFieldId(), type: "short_text", label: "New question" }] }] })}>Add step</Button>
      </div>

      <div className="grid gap-4 md:grid-cols-2">
        <div className="space-y-2">
          <h3 className="font-semibold">Roles</h3>
          {b.roles.map((r, i) => (
            <div key={i} className="space-y-2 rounded-lg border border-border p-3">
              <div className="flex gap-2">
                <Input aria-label="Role label" value={r.label} onChange={(e) => setB({ ...b, roles: b.roles.map((x, j) => (j === i ? { ...x, label: e.target.value, id: slug(e.target.value, `role_${i + 1}`) } : x)) })} />
                <Button variant="ghost" size="sm" disabled={b.roles.length === 1} onClick={() => setB({ ...b, roles: b.roles.filter((_, j) => j !== i) })}>Remove</Button>
              </div>
              <details><summary className="cursor-pointer text-sm text-muted">Required qualifications ({r.required_assessment_version_ids?.length ?? 0})</summary>
                <AssessmentPicker value={r.required_assessment_version_ids ?? []} onChange={(v) => setB({ ...b, roles: b.roles.map((x, j) => (j === i ? { ...x, required_assessment_version_ids: v } : x)) })} />
              </details>
            </div>
          ))}
          <Button variant="secondary" size="sm" onClick={() => setB({ ...b, roles: [...b.roles, { id: `role_${b.roles.length + 1}`, label: "Reviewer", required_assessment_version_ids: [] }] })}>Add role</Button>
        </div>
        <div className="space-y-2">
          <h3 className="font-semibold">Categories and quotas</h3>
          {b.categories.map((c: Category, i) => (
            <div key={i} className="flex gap-2">
              <Input aria-label="Category label" value={c.label} onChange={(e) => setB({ ...b, categories: b.categories.map((x, j) => (j === i ? { ...x, label: e.target.value, id: slug(e.target.value, `cat_${i + 1}`) } : x)) })} />
              <Input aria-label="Quota" className="w-24" type="number" min={1} placeholder="Quota" value={c.quota ?? ""} onChange={(e) => setB({ ...b, categories: b.categories.map((x, j) => (j === i ? { ...x, quota: e.target.value ? Number(e.target.value) : null } : x)) })} />
              <Button variant="ghost" size="sm" onClick={() => setB({ ...b, categories: b.categories.filter((_, j) => j !== i) })}>Remove</Button>
            </div>
          ))}
          <Button variant="secondary" size="sm" onClick={() => setB({ ...b, categories: [...b.categories, { id: `cat_${b.categories.length + 1}`, label: "New category", quota: null }] })}>Add category</Button>
          <h3 className="pt-2 font-semibold">Form policy</h3>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={!!b.policy.rules.ai_written_briefs_prohibited}
            onChange={(e) => setB({ ...b, policy: { ...b.policy, rules: e.target.checked ? { ai_written_briefs_prohibited: true } : {} } })} /> Prohibit AI-written proposals</label>
          <p className="text-xs text-muted">A form can add rules and declarations, never relax the project or platform policy.</p>
        </div>
      </div>
      <ErrorBox error={save.error} />
      <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onDone}>Cancel</Button><Button loading={save.isPending} onClick={() => save.mutate()}>Save draft</Button></div>
    </Card>
  );
}

/** Proposal forms for one project: versioned, drafts editable, published versions immutable. */
export function ProposalFormsPanel({ projectId }: { projectId: string }) {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["proposal-forms", projectId], queryFn: () => api<ProposalForm[]>(`/ops/projects/${projectId}/proposal-forms`) });
  const [editing, setEditing] = useState<ProposalForm | "new" | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["proposal-forms", projectId] });
  const act = useMutation({
    mutationFn: ({ id, action }: { id: string; action: "publish" | "close" | "versions" }) => post(`/ops/proposal-forms/${id}/${action}`),
    onSuccess: (_, v) => { toast.success(v.action === "versions" ? "New draft version created" : v.action === "publish" ? "Published" : "Closed"); refresh(); },
  });
  if (q.isLoading) return <Spinner />;
  if (editing) return <FormEditor projectId={projectId} form={editing === "new" ? null : editing} onDone={() => setEditing(null)} />;
  const forms = [...(q.data ?? [])].reverse();
  return (
    <div className="space-y-3">
      <div className="flex items-center justify-between">
        <p className="text-sm text-muted">Multi-step proposal forms for this project. Published versions can&apos;t change; proposals keep the version they were written against.</p>
        {!forms.some((f) => f.status === "draft") && <Button size="sm" onClick={() => setEditing("new")}>New form</Button>}
      </div>
      <ErrorBox error={q.error || act.error} />
      {forms.length === 0 ? <Empty title="No proposal forms yet" /> : forms.map((f) => (
        <Card key={f.id} className="space-y-2">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div><p className="font-medium">{f.title} <Badge>v{f.version}</Badge></p>
              <p className="text-xs text-muted">{f.sections.length} steps · {f.sections.reduce((n, s) => n + s.fields.length, 0)} questions · roles {f.roles.map((r) => r.label).join(", ")}{f.published_at && ` · published ${dateTime(f.published_at)}`}</p></div>
            <StatusBadge status={f.status} />
          </div>
          {f.policy_check && f.policy_check.findings.length > 0 && <FindingList findings={f.policy_check.findings} />}
          <div className="flex gap-2">
            {f.status === "draft" && <><Button size="sm" variant="secondary" onClick={() => setEditing(f)}>Edit</Button>
              <Button size="sm" loading={act.isPending} disabled={f.policy_check?.outcome === "blocked"} onClick={() => act.mutate({ id: f.id, action: "publish" })}>Publish</Button></>}
            {f.status === "published" && <Button size="sm" variant="secondary" onClick={() => act.mutate({ id: f.id, action: "close" })}>Close</Button>}
            {f.status !== "draft" && !forms.some((x) => x.status === "draft") && <Button size="sm" variant="secondary" onClick={() => act.mutate({ id: f.id, action: "versions" })}>New version</Button>}
            <a className="self-center text-xs text-primary hover:underline" href={`/ops/compliance?subject_type=proposal_form&subject_id=${f.id}&label=${encodeURIComponent(`${f.title} v${f.version}`)}`}>Ask the compliance assistant</a>
          </div>
        </Card>
      ))}
    </div>
  );
}

/** Options are edited as raw lines (blank lines survive while typing) and applied on blur. An option keeps its id while
 * its text is unchanged, and new ids are made unique even when labels slug the same ("C++" and "C#"). */
function OptionsEditor({ options, onChange }: { options: { id: string; text: string }[]; onChange: (o: { id: string; text: string }[]) => void }) {
  const [raw, setRaw] = useState(options.map((o) => o.text).join("\n"));
  const commit = () => {
    const used = new Set<string>();
    const next = raw.split("\n").map((t) => t.trim()).filter(Boolean).map((text, i) => {
      const base = (options.find((o) => o.text === text)?.id ?? slug(text, `o${i + 1}`)).slice(0, 34);
      let id = base;
      for (let n = 2; used.has(id); n++) id = `${base}_${n}`;
      used.add(id);
      return { id, text };
    });
    onChange(next);
  };
  return <Textarea aria-label="Options" rows={3} placeholder="One option per line" value={raw} onChange={(e) => setRaw(e.target.value)} onBlur={commit} />;
}
