"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { AiWorking } from "@/components/ai";
import { Button, Callout, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import type { Project } from "@/lib/types";

export default function GenerateAssessment() {
  const router = useRouter();
  const projects = useQuery({ queryKey: ["projects"], queryFn: () => api<Project[]>("/ops/projects") });
  const [f, setF] = useState({ name: "", project_id: "", skills: [] as string[], task_type: "", job_description: "", kind: "practical", question_count: 5 });
  const gen = useMutation({
    mutationFn: () => post<{ id: string }>("/ops/assessments/generate", { ...f, project_id: f.project_id || null, name: f.name || null }),
    onSuccess: (d) => router.push(`/ops/assessments/${d.id}`),
  });
  return (
    <>
      <PageHeader title="Generate an assessment" subtitle="The AI drafts questions, deliverables and rubrics from the brief. You review, edit, optionally pilot with trusted experts, then publish." />
      <ol className="mb-5 flex flex-wrap gap-x-6 gap-y-2 text-[13px] text-muted" aria-label="How generation works">
        {["Describe the work", "AI drafts questions and rubrics", "You review and edit", "Pilot (optional), then approve and publish"].map((t, i) => (
          <li key={t} className="flex items-center gap-2"><span className="tnum grid size-5 place-items-center rounded-full bg-surface-3 text-[11px] font-semibold text-foreground">{i + 1}</span>{t}</li>
        ))}
      </ol>
      <Card className="space-y-5">
        <fieldset disabled={gen.isPending} className="grid gap-4 md:grid-cols-2">
          <Field label="Project (optional)" hint="Its description, skills and domains are used as context.">
            <Select value={f.project_id} onChange={(e) => setF({ ...f, project_id: e.target.value })}>
              <option value="">None</option>{projects.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
            </Select>
          </Field>
          <Field label="Name (optional)"><Input value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
          <Field label="Skills to test"><TagInput value={f.skills} onChange={(skills) => setF({ ...f, skills })} placeholder="e.g. Python, slide design" /></Field>
          <Field label="Task type" hint="What the experts will actually do on the project."><Input value={f.task_type} onChange={(e) => setF({ ...f, task_type: e.target.value })} placeholder="Review model-written presentations for factual errors" /></Field>
          <Field label="Kind">
            <Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>
              <option value="practical">Practical (with deliverable upload)</option><option value="mixed">Mixed</option><option value="written">Written</option><option value="quiz">Quiz</option>
            </Select>
          </Field>
          <Field label="Questions"><Input className="tnum" type="number" min={2} max={12} value={f.question_count} onChange={(e) => setF({ ...f, question_count: Number(e.target.value) })} /></Field>
          <Field label="Job description (optional)" className="md:col-span-2"><Textarea rows={6} value={f.job_description} onChange={(e) => setF({ ...f, job_description: e.target.value })} /></Field>
        </fieldset>
        <AiWorking running={gen.isPending} title="Drafting the assessment"
          detail={<>Writing {f.question_count} {f.kind} question{f.question_count === 1 ? "" : "s"}{f.skills.length ? ` on ${f.skills.join(", ")}` : ""}, with instructions and marking rubrics. Invalid questions are dropped and counted, never silently kept.</>} />
        {gen.error ? (
          <ErrorBox error={gen.error} />
        ) : !gen.isPending && (
          <Callout tone="neutral">Only the brief above is sent to the AI provider (no candidate data). Without an AI provider configured, a labelled template draft is created instead. The result is always an editable draft that needs your approval before publishing.</Callout>
        )}
        <div className="flex flex-wrap items-center gap-3 border-t border-border pt-4">
          <Button loading={gen.isPending} onClick={() => gen.mutate()}><Sparkles className="size-4" /> {gen.isError ? "Try again" : "Generate draft"}</Button>
          {gen.isPending && <span className="text-xs text-muted">You&apos;ll be taken to the draft when it&apos;s ready.</span>}
        </div>
      </Card>
    </>
  );
}
