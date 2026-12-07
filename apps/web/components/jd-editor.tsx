"use client";
import { useMutation } from "@tanstack/react-query";
import { Eye, PencilLine, Sparkles } from "lucide-react";
import { useState } from "react";
import { toast } from "sonner";
import { JobDescription } from "@/components/job-description";
import { Badge, Button, Callout, Field, Input, TabBar, Textarea } from "@/components/ui";
import { post } from "@/lib/api";
import type { JobDetails } from "@/lib/types";

const LIST_FIELDS: { key: keyof JobDetails; label: string }[] = [
  { key: "responsibilities", label: "Responsibilities" }, { key: "mandatory_qualifications", label: "Mandatory qualifications" },
  { key: "preferred_qualifications", label: "Preferred qualifications" }, { key: "process", label: "Recruitment and onboarding steps (in order)" },
];
const toLines = (v: unknown) => (Array.isArray(v) ? v.join("\n") : "");
const fromLines = (s: string) => s.split("\n").map((x) => x.trim()).filter(Boolean);

/** Structured job description editor with preview and an optional AI draft that a person must review before publishing. */
export function JdEditor({ value, onChange, draftInput }: { value: JobDetails; onChange: (d: JobDetails) => void; draftInput: () => Record<string, unknown> }) {
  const [tab, setTab] = useState<"edit" | "preview">("edit");
  // Lists are edited as text and parsed on change; a key forces a refresh after an AI draft replaces them.
  const [rev, setRev] = useState(0);
  const draft = useMutation({
    mutationFn: () => post<{ provider: string; details: JobDetails; note: string }>("/ops/jobs/draft-description", draftInput()),
    onSuccess: (r) => { onChange({ ...r.details, human_reviewed: false }); setRev((x) => x + 1); toast.success(r.provider === "ai" ? "AI draft added" : "Template draft added", { description: r.note }); },
    onError: (e) => toast.error((e as Error).message),
  });
  const set = (p: Partial<JobDetails>) => onChange({ ...value, ...p });
  return (
    <div className="space-y-4" data-testid="jd-editor">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <TabBar label="Description editor" value={tab} onChange={setTab} layoutId="jd-tab"
          items={[{ value: "edit", label: <span className="inline-flex items-center gap-1.5"><PencilLine className="size-4" aria-hidden />Edit</span> },
                  { value: "preview", label: <span className="inline-flex items-center gap-1.5"><Eye className="size-4" aria-hidden />Candidate preview</span> }]} />
        <Button type="button" size="sm" variant="secondary" loading={draft.isPending} onClick={() => draft.mutate()}><Sparkles className="size-4" aria-hidden />Draft with AI</Button>
      </div>
      {value.ai_assisted && (
        <Callout tone={value.human_reviewed ? "success" : "warning"} title={value.human_reviewed ? "Reviewed by a person" : "Includes AI-drafted text"}>
          <label className="mt-1 flex items-center gap-2 text-sm">
            <input type="checkbox" checked={!!value.human_reviewed} onChange={(e) => set({ human_reviewed: e.target.checked })} data-testid="jd-reviewed" />
            I have checked every line against what is actually agreed. Publishing is blocked until this is ticked.
          </label>
        </Callout>
      )}
      {tab === "preview" ? <JobDescription job={{ description: "", requirements: [], details: value }} /> : (
        <div className="space-y-3" key={rev}>
          <Field label="Overview" htmlFor="jd-overview"><Textarea id="jd-overview" rows={3} value={value.overview ?? ""} onChange={(e) => set({ overview: e.target.value })} /></Field>
          <Field label="Project context" htmlFor="jd-context"><Textarea id="jd-context" rows={2} value={value.project_context ?? ""} onChange={(e) => set({ project_context: e.target.value })} /></Field>
          <div className="grid gap-3 md:grid-cols-2">
            {LIST_FIELDS.map((f) => (
              <Field key={f.key} label={f.label} hint="One per line" htmlFor={`jd-${f.key}`}>
                <Textarea id={`jd-${f.key}`} rows={4} defaultValue={toLines(value[f.key])} onBlur={(e) => set({ [f.key]: fromLines(e.target.value) } as Partial<JobDetails>)} />
              </Field>
            ))}
          </div>
          <div className="grid gap-3 md:grid-cols-3">
            <Field label="Commitment" htmlFor="jd-commit"><Input id="jd-commit" value={value.commitment ?? ""} onChange={(e) => set({ commitment: e.target.value })} /></Field>
            <Field label="Compensation note" htmlFor="jd-comp" hint="Advertised terms only, never a guarantee"><Input id="jd-comp" value={value.compensation_note ?? ""} onChange={(e) => set({ compensation_note: e.target.value })} /></Field>
            <Field label="Payment schedule" htmlFor="jd-pay"><Input id="jd-pay" value={value.payment_schedule ?? ""} onChange={(e) => set({ payment_schedule: e.target.value })} /></Field>
          </div>
          {value.ai_assisted && <p className="text-xs text-muted"><Badge tone="warning">AI-assisted</Badge> The draft uses only the facts in this form; it never invents clients, pay or guarantees.</p>}
        </div>
      )}
    </div>
  );
}
