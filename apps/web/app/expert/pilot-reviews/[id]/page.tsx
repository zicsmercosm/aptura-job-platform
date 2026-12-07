"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, Field, Input, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type Q = { id: string; type: string; prompt: string; points: number; options?: { id: string; text: string }[]; correct?: string[]; correct_value?: number; rubric?: { criterion: string; weight: number }[] };
type P = { id: string; status: string; assessment: string; version: number; version_status: string; instructions: string; deliverables: string[];
  policy: { permitted_tools?: string; confidentiality?: string; adjustments?: string; rules?: Record<string, unknown>;
    declarations?: { id: string; text: string }[] } | null; questions: Q[]; reference_files: { id: string; filename: string }[];
  clarity_rating: number | null; difficulty_rating: number | null; feedback: string | null };

// The policy holds text fields plus structured rules and declarations: render each kind as text, never an object.
function PolicySummary({ policy }: { policy: NonNullable<P["policy"]> }) {
  const text = (["permitted_tools", "confidentiality", "adjustments"] as const).filter((k) => typeof policy[k] === "string" && policy[k]);
  const rules = Object.entries(policy.rules ?? {}).filter(([, v]) => v !== null && v !== undefined && v !== false && v !== "");
  const show = (v: unknown) => (typeof v === "string" || typeof v === "number" ? String(v) : v === true ? "yes" : Array.isArray(v) ? v.map(String).join(", ") : JSON.stringify(v));
  return (
    <div className="mt-2 space-y-1 text-xs text-muted">
      {text.map((k) => <p key={k}>{k.replaceAll("_", " ")}: {policy[k]}</p>)}
      {rules.map(([k, v]) => <p key={k}>{k.replaceAll("_", " ")}: {show(v)}</p>)}
      {(policy.declarations ?? []).length > 0 && <div><p>Declarations the expert confirms:</p>
        <ul className="list-disc pl-5">{policy.declarations!.map((d) => <li key={d.id}>{d.text}</li>)}</ul></div>}
    </div>
  );
}

export default function PilotReview({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["pilot", id], queryFn: () => api<P>(`/me/pilot-reviews/${id}`) });
  const [clarity, setClarity] = useState("");
  const [difficulty, setDifficulty] = useState("");
  const [feedback, setFeedback] = useState("");
  const send = useMutation({
    mutationFn: () => post(`/me/pilot-reviews/${id}`, { clarity_rating: Number(clarity), difficulty_rating: Number(difficulty), feedback }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["pilot", id] }); qc.invalidateQueries({ queryKey: ["pilots"] }); toast.success("Feedback sent"); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const p = q.data;
  const done = p.status === "submitted";
  const ok = (v: string) => Number(v) >= 1 && Number(v) <= 5;
  return (
    <>
      <PageHeader title={`Pilot: ${p.assessment} v${p.version}`} subtitle={<span className="flex items-center gap-2">Draft preview with answer keys <StatusBadge status={p.status} /></span>} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-4">
          <Card><p className="whitespace-pre-wrap text-sm">{p.instructions}</p>
            {p.deliverables?.length > 0 && <p className="mt-2 text-sm">Deliverables: {p.deliverables.join(", ")}</p>}
            {p.reference_files.map((f) => <a key={f.id} className="mr-3 text-sm text-primary underline" href={`/api/v1/assessment-files/${f.id}/download`}>{f.filename}</a>)}
            {p.policy && <PolicySummary policy={p.policy} />}
          </Card>
          {p.questions.map((x, i) => (
            <Card key={x.id}>
              <div className="flex justify-between gap-2"><p className="font-medium">Q{i + 1}. {x.prompt}</p><Badge>{x.type} · {x.points} pts</Badge></div>
              {x.options && <ul className="mt-2 text-sm">{x.options.map((o) => <li key={o.id}>{x.correct?.includes(o.id) ? "✓ " : "○ "}{o.text}</li>)}</ul>}
              {x.correct_value != null && <p className="mt-2 text-sm">Expected: {x.correct_value}</p>}
              {x.rubric && x.rubric.length > 0 && <ul className="mt-2 text-sm text-muted">{x.rubric.map((r) => <li key={r.criterion}>{r.criterion} ×{r.weight}</li>)}</ul>}
            </Card>
          ))}
        </div>
        <Card className="h-fit space-y-3">
          <Field label="Clarity (1–5)" htmlFor="c"><Input id="c" type="number" min={1} max={5} disabled={done} value={done ? String(p.clarity_rating) : clarity} onChange={(e) => setClarity(e.target.value)} /></Field>
          <Field label="Difficulty (1 easy – 5 hard)" htmlFor="d"><Input id="d" type="number" min={1} max={5} disabled={done} value={done ? String(p.difficulty_rating) : difficulty} onChange={(e) => setDifficulty(e.target.value)} /></Field>
          <Field label="Feedback" htmlFor="f"><Textarea id="f" rows={5} disabled={done} value={done ? p.feedback ?? "" : feedback} onChange={(e) => setFeedback(e.target.value)} /></Field>
          {!done && <Button className="w-full" loading={send.isPending} disabled={!ok(clarity) || !ok(difficulty) || feedback.trim().length < 10} onClick={() => send.mutate()}>Send feedback</Button>}
        </Card>
      </div>
    </>
  );
}
