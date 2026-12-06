"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Plus, Trash2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Button, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
import { post } from "@/lib/api";

type QType = "mcq" | "multi_select" | "short_text" | "long_text";
type Q = { id: string; type: QType; prompt: string; points: number; options: { id: string; text: string }[]; correct: string[]; rubric: { criterion: string; weight: number; guidance: string }[] };

let seq = 0;
const newQ = (type: QType = "mcq"): Q => {
  seq += 1;
  return {
    id: `q${Date.now().toString(36)}${seq}`, type, prompt: "", points: type === "long_text" ? 5 : 1,
    options: type.startsWith("m") ? [{ id: "a", text: "" }, { id: "b", text: "" }] : [], correct: [],
    rubric: type.endsWith("text") ? [{ criterion: "Accuracy", weight: 1, guidance: "" }] : [],
  };
};

export default function NewAssessment() {
  const router = useRouter();
  const qc = useQueryClient();
  const [meta, setMeta] = useState({ name: "", description: "", skill_tags: [] as string[], instructions: "", passing_score: 70, max_attempts: 2, validity_days: 365, time_limit_minutes: "", auto_decide: true });
  const [qs, setQs] = useState<Q[]>([newQ()]);
  const upd = (i: number, p: Partial<Q>) => setQs(qs.map((q, j) => (j === i ? { ...q, ...p } : q)));
  const create = useMutation({
    mutationFn: () => post("/ops/assessments", {
      name: meta.name, description: meta.description, skill_tags: meta.skill_tags,
      version: {
        instructions: meta.instructions, passing_score: meta.passing_score, max_attempts: meta.max_attempts, validity_days: meta.validity_days,
        time_limit_minutes: meta.time_limit_minutes ? Number(meta.time_limit_minutes) : null, auto_decide: meta.auto_decide,
        questions: qs.map((q, i) => ({ ...q, id: `q${i + 1}`, options: q.type.startsWith("m") ? q.options : [], correct: q.type.startsWith("m") ? q.correct : [], rubric: q.type.endsWith("text") ? q.rubric : [] })),
      },
    }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["assessments"] }); router.push("/ops/assessments"); },
  });

  return (
    <>
      <PageHeader title="New assessment" subtitle="Quiz questions are marked automatically. Written answers are graded against your rubric (AI-suggested when enabled, always reviewable)." />
      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); create.mutate(); }}>
        <Card className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="aname"><Input id="aname" required minLength={3} value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></Field>
            <Field label="Skill tags" htmlFor="atags" hint="Used to match scores to project requirements"><TagInput id="atags" value={meta.skill_tags} onChange={(v) => setMeta({ ...meta, skill_tags: v })} /></Field>
          </div>
          <Field label="Description" htmlFor="adesc"><Textarea id="adesc" rows={2} value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} /></Field>
          <Field label="Instructions for candidates" htmlFor="ainst"><Textarea id="ainst" rows={2} value={meta.instructions} onChange={(e) => setMeta({ ...meta, instructions: e.target.value })} /></Field>
          <div className="grid gap-4 sm:grid-cols-4">
            <Field label="Pass mark (%)" htmlFor="pm"><Input id="pm" type="number" min={1} max={100} value={meta.passing_score} onChange={(e) => setMeta({ ...meta, passing_score: Number(e.target.value) })} /></Field>
            <Field label="Max attempts" htmlFor="ma"><Input id="ma" type="number" min={1} max={10} value={meta.max_attempts} onChange={(e) => setMeta({ ...meta, max_attempts: Number(e.target.value) })} /></Field>
            <Field label="Valid for (days)" htmlFor="vd"><Input id="vd" type="number" min={1} value={meta.validity_days} onChange={(e) => setMeta({ ...meta, validity_days: Number(e.target.value) })} /></Field>
            <Field label="Time limit (min)" htmlFor="tl"><Input id="tl" type="number" min={1} value={meta.time_limit_minutes} onChange={(e) => setMeta({ ...meta, time_limit_minutes: e.target.value })} placeholder="None" /></Field>
          </div>
          <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={meta.auto_decide} onChange={(e) => setMeta({ ...meta, auto_decide: e.target.checked })} /> Decide quiz results automatically (otherwise every attempt goes to review)</label>
        </Card>

        {qs.map((q, i) => (
          <Card key={q.id} className="space-y-3">
            <div className="flex items-center gap-3">
              <span className="font-semibold">Q{i + 1}</span>
              <Select aria-label="Question type" className="w-48" value={q.type} onChange={(e) => { const t = e.target.value as QType; upd(i, { ...newQ(t), id: q.id, prompt: q.prompt }); }}>
                <option value="mcq">Single choice</option><option value="multi_select">Multiple choice</option><option value="short_text">Short answer</option><option value="long_text">Long answer</option>
              </Select>
              <Input aria-label="Points" type="number" min={0.5} step={0.5} className="w-24" value={q.points} onChange={(e) => upd(i, { points: Number(e.target.value) })} />
              <span className="text-sm text-muted">points</span>
              <Button type="button" variant="ghost" size="sm" className="ml-auto" disabled={qs.length === 1} onClick={() => setQs(qs.filter((_, j) => j !== i))} aria-label="Delete question"><Trash2 className="h-4 w-4" /></Button>
            </div>
            <Textarea aria-label="Question prompt" rows={2} required minLength={3} value={q.prompt} onChange={(e) => upd(i, { prompt: e.target.value })} placeholder="Question" />
            {q.type.startsWith("m") ? (
              <div className="space-y-2">
                {q.options.map((o, k) => (
                  <div key={o.id} className="flex items-center gap-2">
                    <input type={q.type === "mcq" ? "radio" : "checkbox"} name={`c-${q.id}`} aria-label="Correct answer" checked={q.correct.includes(o.id)}
                      onChange={(e) => upd(i, { correct: q.type === "mcq" ? [o.id] : e.target.checked ? [...q.correct, o.id] : q.correct.filter((c) => c !== o.id) })} />
                    <Input aria-label={`Option ${o.id}`} required value={o.text} onChange={(e) => upd(i, { options: q.options.map((x, m) => (m === k ? { ...x, text: e.target.value } : x)) })} placeholder={`Option ${o.id.toUpperCase()}`} />
                    <Button type="button" variant="ghost" size="sm" disabled={q.options.length <= 2} onClick={() => upd(i, { options: q.options.filter((_, m) => m !== k), correct: q.correct.filter((c) => c !== o.id) })} aria-label="Remove option"><Trash2 className="h-4 w-4" /></Button>
                  </div>
                ))}
                <div className="flex items-center gap-3">
                  <Button type="button" variant="ghost" size="sm" onClick={() => upd(i, { options: [...q.options, { id: String.fromCharCode(97 + q.options.length), text: "" }] })}><Plus className="h-4 w-4" /> Option</Button>
                  {q.correct.length === 0 && <span className="text-xs text-warning">Mark the correct answer</span>}
                </div>
              </div>
            ) : (
              <div className="space-y-2">
                <p className="text-xs font-semibold uppercase text-muted">Rubric</p>
                {q.rubric.map((c, k) => (
                  <div key={k} className="grid gap-2 sm:grid-cols-[1fr_80px_2fr_auto]">
                    <Input aria-label="Criterion" required value={c.criterion} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, criterion: e.target.value } : x)) })} placeholder="Criterion" />
                    <Input aria-label="Weight" type="number" min={0.1} step={0.1} value={c.weight} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, weight: Number(e.target.value) } : x)) })} />
                    <Input aria-label="Guidance" value={c.guidance} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, guidance: e.target.value } : x)) })} placeholder="What a strong answer includes" />
                    <Button type="button" variant="ghost" size="sm" disabled={q.rubric.length === 1} onClick={() => upd(i, { rubric: q.rubric.filter((_, m) => m !== k) })} aria-label="Remove criterion"><Trash2 className="h-4 w-4" /></Button>
                  </div>
                ))}
                <Button type="button" variant="ghost" size="sm" onClick={() => upd(i, { rubric: [...q.rubric, { criterion: "", weight: 1, guidance: "" }] })}><Plus className="h-4 w-4" /> Criterion</Button>
              </div>
            )}
          </Card>
        ))}
        <div className="flex gap-2">
          <Button type="button" variant="secondary" onClick={() => setQs([...qs, newQ("mcq")])}><Plus className="h-4 w-4" /> Quiz question</Button>
          <Button type="button" variant="secondary" onClick={() => setQs([...qs, newQ("long_text")])}><Plus className="h-4 w-4" /> Written question</Button>
        </div>
        {create.error && <ErrorBox error={create.error} />}
        <div className="flex justify-end gap-2"><Button type="button" variant="secondary" onClick={() => router.back()}>Cancel</Button><Button type="submit" loading={create.isPending}>Create assessment</Button></div>
      </form>
    </>
  );
}
