"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { toast } from "sonner";
import { Sparkles } from "lucide-react";
import { AiOriginBadge, AiWorking, HumanDecisionBadge } from "@/components/ai";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, PageHeader, PageSkeleton, SectionHeader, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type LiveSeg = { seq: number; speaker: string; kind: string; question_id: string | null; text: string; uncertain: boolean; interrupted: boolean; at: string | null };
type LiveOps = { transcript: LiveSeg[]; uncertain_segments: number;
  room: { status: string; end_reason: string | null; joins: number; transport: string; events: { at?: string; event?: string }[];
    telemetry: { model?: string; llm_tokens?: { prompt?: number; completion?: number }; response_latency?: { p50?: number; max?: number }; errors?: unknown[]; technical_failure?: boolean } } | null };
const TECH_END = new Set(["provider_failure", "agent_lost", "agent_error", "room_error", "agent_shutdown", "hard_stop",
  "answer_save_failed", "end_unconfirmed"]);

/** The live interview's speaker-attributed transcript and how the call went. Reviewers decide; nothing here is a score. */
function LiveTranscript({ live }: { live: LiveOps }) {
  const r = live.room, t = r?.telemetry ?? {};
  return (
    <Card className="space-y-3" data-testid="live-transcript">
      <SectionHeader title="Live AI interview transcript" description="Speech-to-text from a spoken interview. No audio or video was recorded; nothing about voice, accent or appearance was analysed." />
      <p className="flex flex-wrap gap-1.5 text-xs">
        {r && (r.status === "ended"
          ? <Badge tone={r.end_reason && TECH_END.has(r.end_reason) ? "warning" : "neutral"}>Ended: {(r.end_reason ?? "ended").replaceAll("_", " ")}</Badge>
          : <Badge tone="info">Call {r.status.replaceAll("_", " ")}</Badge>)}
        {r && <Badge>{r.joins} join{r.joins === 1 ? "" : "s"}</Badge>}
        {r?.transport === "fixture" && <Badge tone="warning">Test transport (scripted)</Badge>}
        {live.uncertain_segments > 0 && <Badge tone="warning">{live.uncertain_segments} unclear segment(s)</Badge>}
        {t.model && <Badge>{t.model}</Badge>}
        {t.response_latency?.p50 != null && <Badge>Response p50 {t.response_latency.p50.toFixed(1)} s</Badge>}
        {t.llm_tokens && <Badge>{(t.llm_tokens.prompt ?? 0) + (t.llm_tokens.completion ?? 0)} tokens</Badge>}
      </p>
      {r?.end_reason && TECH_END.has(r.end_reason) && <Callout tone="warning" title="Technical failure">The call stopped for a technical reason. This is not a fail: review what was said, or void the attempt so it doesn&apos;t count.</Callout>}
      <ol className="max-h-[28rem] space-y-1.5 overflow-y-auto text-sm">
        {live.transcript.filter((x) => x.speaker !== "system").map((x) => (
          <li key={x.seq} className={x.speaker === "candidate" ? "rounded-md bg-surface-2 px-2 py-1" : "px-2 py-1 text-muted"}>
            <span className="font-medium text-foreground">{x.speaker === "candidate" ? "Candidate" : "AI interviewer"}{x.at ? <span className="tnum ml-1 text-xs font-normal text-muted">{new Date(x.at).toLocaleTimeString()}</span> : null}: </span>
            {x.text}{x.uncertain && <Badge tone="warning" className="ml-1.5">Unclear transcription</Badge>}{x.interrupted && <Badge className="ml-1.5">Interrupted</Badge>}
          </li>
        ))}
        {live.transcript.length === 0 && <li className="text-muted">Nothing was said.</li>}
      </ol>
    </Card>
  );
}

type Dim = { dimension: string; score: number | null; evidence: string[]; rationale: string };
type S = { id: string; expert_name: string; template: string; status: string; version?: number | null; attempt_no?: number; source?: string;
  deadline_at?: string | null; due_at?: string | null; voided_reason?: string | null;
  timing?: { duration_minutes?: number; extra_minutes?: number; finalised_by?: string; unanswered?: string[]; started_at?: string; submitted_at?: string };
  rubric?: { criterion: string; competency?: string | null; description?: string; weight?: number }[];
  questions: { id: string; prompt: string; guidance?: string; reviewer_guidance?: string; competency?: string | null; source?: string; required?: boolean }[];
  live?: LiveOps | null;
  answers: Record<string, { text?: string; transcript_source?: string; audio_id?: string; uncertain?: boolean }>; audio: { id: string; question_id: string; filename: string }[];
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
  const [adj, setAdj] = useState({ extra_minutes: "", extend_days: "", reason: "" });
  const adjust = useMutation({
    mutationFn: () => post<S>(`/ops/interviews/${id}/adjust`, { extra_minutes: Number(adj.extra_minutes) || 0, extend_days: Number(adj.extend_days) || 0, reason: adj.reason }),
    onSuccess: (v) => { set(v); setAdj({ extra_minutes: "", extend_days: "", reason: "" }); toast.success("Adjustment recorded"); }, onError: (e) => toast.error((e as Error).message),
  });
  const voidIt = useMutation({
    mutationFn: () => post<S>(`/ops/interviews/${id}/void`, { reason: adj.reason }),
    onSuccess: (v) => { set(v); toast.success("Attempt cancelled; it doesn't count as an attempt"); }, onError: (e) => toast.error((e as Error).message),
  });
  if (q.isLoading) return <PageSkeleton label="Loading interview" rows={2} />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const s = q.data;
  const ev = s.evaluation;
  return (
    <>
      <PageHeader title={`${s.expert_name}: ${s.template}`} subtitle={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={s.status} />{s.version && <Badge>v{s.version}</Badge>}{s.attempt_no && <Badge>Attempt {s.attempt_no}</Badge>}{s.source && <Badge>{s.source}</Badge>}<HumanDecisionBadge decided={s.status === "decided"} /></span>} />
      {s.timing?.finalised_by === "deadline" && <Callout className="mb-4" tone="info" title="Finalised at the deadline">Saved answers were submitted automatically.{s.timing.unanswered?.length ? ` Unanswered: ${s.timing.unanswered.join(", ")}.` : ""} This is not an automatic fail.</Callout>}
      {s.status === "voided" && <Callout className="mb-4" tone="neutral" title="Attempt cancelled">{s.voided_reason}</Callout>}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          {s.live && <LiveTranscript live={s.live} />}
          {s.questions.map((qq, i) => {
            const a = s.answers[qq.id] ?? {};
            return (
              <Card key={qq.id} className="space-y-2">
                <p className="font-medium"><span className="tnum text-muted">Q{i + 1}.</span> {qq.prompt}</p>
                <p className="flex flex-wrap gap-1.5">{qq.competency && <Badge>{qq.competency}</Badge>}{qq.source === "adaptive" && <Badge tone="info">AI follow-up</Badge>}{qq.required === false && <Badge>Optional</Badge>}</p>
                {(qq.reviewer_guidance || qq.guidance) && <p className="text-xs text-muted">Reviewer guidance: {qq.reviewer_guidance || qq.guidance}</p>}
                {s.audio.filter((x) => x.question_id === qq.id).map((x) => <audio key={x.id} controls className="w-full" src={`/api/v1/interview-audio/${x.id}/download`} />)}
                {a.text ? <div className={`whitespace-pre-wrap rounded-lg p-3 text-sm leading-relaxed ${a.transcript_source === "simulated" ? "border border-warning-border bg-warning-soft" : "bg-surface-2"}`}>{a.transcript_source === "simulated" && <p className="mb-1.5"><Badge tone="warning">Simulated transcript, not scored</Badge></p>}{a.text}</div> : <p className="text-sm text-muted">No written answer</p>}
              </Card>
            );
          })}
        </div>
        <div className="space-y-4">
          <Card className="space-y-2">
            <SectionHeader title="AI suggestion" description="Advisory only; your decision is recorded separately."
              action={["submitted", "evaluated"].includes(s.status) && <Button size="sm" variant="secondary" loading={evaluate.isPending} onClick={() => evaluate.mutate()}><Sparkles aria-hidden />{ev ? "Re-run" : "Evaluate"}</Button>} />
            <AiWorking running={evaluate.isPending} title="Evaluating written answers" detail="Scoring each dimension separately; every quote must appear in the answers." />
            {evaluate.isPending ? null : !ev ? <p className="text-sm text-muted">Not evaluated yet. Optional: you can decide without it.</p> : (
              <>
                <AiOriginBadge origin={ev.source === "ai" ? "ai" : "fixture"} model={ev.model} label={ev.source === "ai" ? undefined : ev.source === "fixture" ? "Fixture: no scores" : "Nothing to score"} />
                <ul className="space-y-3">{ev.dimensions.map((d) => (
                  <li key={d.dimension} className="text-sm">
                    <div className="flex items-center justify-between gap-2"><span className="font-medium capitalize">{d.dimension.replaceAll("_", " ")}</span>
                      <span className="flex items-center gap-1.5" aria-label={`${d.score ?? "no"} of 5`}>{[1, 2, 3, 4, 5].map((n) => <span key={n} aria-hidden className={`h-1.5 w-3 rounded-full ${d.score != null && n <= d.score ? "bg-info" : "bg-surface-3"}`} />)}<span className="tnum ml-1 text-xs font-semibold">{d.score ?? "–"}/5</span></span></div>
                    {d.evidence.map((x) => <blockquote key={x} className="mt-1 border-l-2 border-info-border pl-2 text-xs">“{x}”</blockquote>)}{d.rationale && <p className="mt-1 text-xs text-muted">{d.rationale}</p>}</li>
                ))}</ul>
                {ev.summary && <p className="text-sm">{ev.summary}</p>}
                {!!ev.unscored_questions.length && <p className="text-xs text-muted">Not scored: {ev.unscored_questions.join(", ")} (recordings or no text)</p>}
                {!!ev.dropped_unverified_evidence && <p className="text-xs text-warning">{ev.dropped_unverified_evidence} quote(s) dropped: not found in the answers.</p>}
                <p className="text-xs text-muted">Voice, accent and tone are never analysed.</p>
              </>
            )}
          </Card>
          <Card className="space-y-2">
            <SectionHeader title="Your decision" />
            {s.status === "decided" ? <Callout tone="success" title={<span className="flex items-center gap-2">Decision recorded <StatusBadge status={s.outcome ?? ""} /></span>}>{s.feedback}</Callout> : ["submitted", "evaluated"].includes(s.status) ? (
              <>
                {Object.entries(s.dimensions).map(([k, help]) => <Field key={k} label={k.replaceAll("_", " ")} htmlFor={k} hint={help}><Input id={k} type="number" min={1} max={5} value={scores[k] ?? ""} onChange={(e) => setScores({ ...scores, [k]: e.target.value })} /></Field>)}
                <Field label="Outcome" htmlFor="o"><Select id="o" value={outcome} onChange={(e) => setOutcome(e.target.value)}><option value="passed">Passed</option><option value="follow_up">Follow-up needed</option><option value="failed">Not progressing</option></Select></Field>
                <Field label="Feedback (shown to the expert)" htmlFor="r"><Textarea id="r" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
                <Button className="w-full" disabled={reason.trim().length < 5} loading={decide.isPending} onClick={() => decide.mutate()}>Record decision</Button>
              </>
            ) : <p className="text-sm text-muted">Waiting for the expert to submit.</p>}
          </Card>
          {!!s.rubric?.length && (
            <Card className="space-y-1.5"><SectionHeader title="Rubric" />
              <ul className="space-y-1 text-sm">{s.rubric.map((r) => <li key={r.criterion}><span className="font-medium">{r.criterion}</span>{r.weight ? <span className="text-muted"> ×{r.weight}</span> : null}{r.description ? <span className="block text-xs text-muted">{r.description}</span> : null}</li>)}</ul>
            </Card>
          )}
          {["invited", "in_progress", "submitted", "evaluated"].includes(s.status) && (
            <Card className="space-y-2" data-testid="interview-adjust">
              <SectionHeader title="Adjustments and interruptions" description="Audited. Use for an agreed accessibility adjustment, an interruption or a technical failure." />
              {["invited", "in_progress"].includes(s.status) && <div className="grid grid-cols-2 gap-2">
                <Field label="Extra minutes" htmlFor="xm"><Input id="xm" type="number" min={0} max={240} value={adj.extra_minutes} onChange={(e) => setAdj({ ...adj, extra_minutes: e.target.value })} /></Field>
                <Field label="Extend start-by (days)" htmlFor="xd"><Input id="xd" type="number" min={0} max={30} value={adj.extend_days} onChange={(e) => setAdj({ ...adj, extend_days: e.target.value })} /></Field>
              </div>}
              <Field label="Reason (audited)" htmlFor="xr"><Textarea id="xr" rows={2} value={adj.reason} onChange={(e) => setAdj({ ...adj, reason: e.target.value })} /></Field>
              <div className="flex flex-wrap gap-2">
                {["invited", "in_progress"].includes(s.status) && <Button size="sm" disabled={adj.reason.trim().length < 10} loading={adjust.isPending} onClick={() => adjust.mutate()}>Apply adjustment</Button>}
                <Button size="sm" variant="secondary" disabled={adj.reason.trim().length < 10} loading={voidIt.isPending} onClick={() => confirm("Cancel this attempt? It won't count against the expert.") && voidIt.mutate()}>Cancel attempt (technical failure)</Button>
              </div>
            </Card>
          )}
        </div>
      </div>
    </>
  );
}
