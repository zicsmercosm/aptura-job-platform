"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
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
      <Card className="space-y-4">
        <div className="grid gap-4 md:grid-cols-2">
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
          <Field label="Questions"><Input type="number" min={2} max={12} value={f.question_count} onChange={(e) => setF({ ...f, question_count: Number(e.target.value) })} /></Field>
        </div>
        <Field label="Job description (optional)"><Textarea rows={6} value={f.job_description} onChange={(e) => setF({ ...f, job_description: e.target.value })} /></Field>
        <ErrorBox error={gen.error} />
        <p className="text-xs text-muted">Only the brief above is sent to the AI provider (no candidate data). Without an AI provider configured, a labelled template draft is created instead.</p>
        <Button loading={gen.isPending} onClick={() => gen.mutate()}><Sparkles className="size-4" /> Generate draft</Button>
      </Card>
    </>
  );
}
