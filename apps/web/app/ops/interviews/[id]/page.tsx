"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, Field, Input, PageHeader, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type Dim = { dimension: string; score: number | null; evidence: string[]; rationale: string };
type S = { id: string; expert_name: string; template: string; status: string; questions: { id: string; prompt: string; guidance?: string }[];
  answers: Record<string, { text?: string; transcript_source?: string; audio_id?: string }>; audio: { id: string; question_id: string; filename: string }[];
  evaluation: { source: string; model?: string; dimensions: Dim[]; summary: string; unscored_questions: string[]; dropped_unverified_evidence?: number; follow_up_questions?: string[] } | null;
  dimensions: Record<string, string>; outcome: string | null; feedback: string | null; decision_scores: Record<string, number> | null };

export default function OpsInterview({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ops-interview", id], queryFn: () => api<S>(`/ops/interviews/${id}`) });
  const [outcome, setOutcome] = useState("passed");
  const [reason, setReason] = useState("");
  const [scores, setScores] = useState<Record<string, string>>({});
  const set = (v: S) => qc.setQueryData(["ops-interview", id], v);
  const evaluate = useMutation({ mutationFn: () => post<S>(`/ops/interviews/${id}/evaluate`), onSuccess: set, onError: (e) => toast.error((e as Error).message) });
  const decide = useMutation({
    mutationFn: () => post<S>(`/ops/interviews/${id}/decide`, { outcome, reason, scores: Object.fromEntries(Object.entries(scores).filter(([, v]) => v).map(([k, v]) => [k, Number(v)])) }),
    onSuccess: (v) => { set(v); toast.success("Decision recorded"); }, onError: (e) => toast.error((e as Error).message),
  });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const s = q.data;
  const ev = s.evaluation;
  return (
    <>
      <PageHeader title={`${s.expert_name}: ${s.template}`} subtitle={<StatusBadge status={s.status} />} />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          {s.questions.map((qq, i) => {
            const a = s.answers[qq.id] ?? {};
            return (
              <Card key={qq.id} className="space-y-2">
                <p className="font-medium">Q{i + 1}. {qq.prompt}</p>
                {qq.guidance && <p className="text-xs text-muted">Reviewer guidance: {qq.guidance}</p>}
                {s.audio.filter((x) => x.question_id === qq.id).map((x) => <audio key={x.id} controls className="w-full" src={`/api/v1/interview-audio/${x.id}/download`} />)}
                {a.text ? <p className={`whitespace-pre-wrap rounded-lg p-3 text-sm ${a.transcript_source === "simulated" ? "bg-warning-soft" : "bg-surface-2"}`}>{a.text} {a.transcript_source === "simulated" && <Badge tone="warning">Simulated transcript, not scored</Badge>}</p> : <p className="text-sm text-muted">No written answer</p>}
              </Card>
            );
          })}
        </div>
        <div className="space-y-4">
          <Card className="space-y-2">
            <div className="flex items-center justify-between"><p className="font-semibold">AI suggestion</p>
              {["submitted", "evaluated"].includes(s.status) && <Button size="sm" variant="secondary" loading={evaluate.isPending} onClick={() => evaluate.mutate()}>{ev ? "Re-run" : "Evaluate"}</Button>}</div>
            {!ev ? <p className="text-sm text-muted">Not evaluated yet. Optional: you can decide without it.</p> : (
              <>
                <Badge tone={ev.source === "ai" ? "info" : "neutral"}>{ev.source === "ai" ? `AI (${ev.model})` : ev.source === "fixture" ? "Fixture: no scores" : "Nothing to score"}</Badge>
                {ev.dimensions.map((d) => (
                  <div key={d.dimension} className="text-sm"><p><span className="font-medium">{d.dimension.replaceAll("_", " ")}</span>: {d.score ?? "–"}/5</p>
                    {d.evidence.map((x) => <p key={x} className="text-xs italic">“{x}”</p>)}{d.rationale && <p className="text-xs text-muted">{d.rationale}</p>}</div>
                ))}
                {ev.summary && <p className="text-sm">{ev.summary}</p>}
                {!!ev.unscored_questions.length && <p className="text-xs text-muted">Not scored: {ev.unscored_questions.join(", ")} (recordings or no text)</p>}
                {!!ev.dropped_unverified_evidence && <p className="text-xs text-warning">{ev.dropped_unverified_evidence} quote(s) dropped: not found in the answers.</p>}
                <p className="text-xs text-muted">Voice, accent and tone are never analysed.</p>
              </>
            )}
          </Card>
          <Card className="space-y-2">
            <p className="font-semibold">Your decision</p>
            {s.status === "decided" ? <p className="text-sm"><StatusBadge status={s.outcome ?? ""} /> {s.feedback}</p> : ["submitted", "evaluated"].includes(s.status) ? (
              <>
                {Object.entries(s.dimensions).map(([k, help]) => <Field key={k} label={k.replaceAll("_", " ")} htmlFor={k} hint={help}><Input id={k} type="number" min={1} max={5} value={scores[k] ?? ""} onChange={(e) => setScores({ ...scores, [k]: e.target.value })} /></Field>)}
                <Field label="Outcome" htmlFor="o"><Select id="o" value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="passed">Passed</option><option value="follow_up">Follow-up needed</option><option value="failed">Not progressing</option></Select></Field>
                <Field label="Feedback (shown to the expert)" htmlFor="r"><Textarea id="r" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
                <Button className="w-full" disabled={reason.trim().length < 5} loading={decide.isPending} onClick={() => decide.mutate()}>Record decision</Button>
              </>
            ) : <p className="text-sm text-muted">Waiting for the expert to submit.</p>}
          </Card>
        </div>
      </div>
    </>
  );
}
