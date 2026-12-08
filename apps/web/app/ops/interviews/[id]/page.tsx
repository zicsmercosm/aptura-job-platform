"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { use, useState } from "react";
import { toast } from "sonner";
import { AlertTriangle, CheckCircle2, MessageSquareQuote, Sparkles } from "lucide-react";
import { AiOriginBadge, AiWorking, HumanDecisionBadge } from "@/components/ai";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, PageHeader, PageSkeleton, SectionHeader, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { cn } from "@/lib/cn";

type LiveSeg = { seq: number; speaker: string; kind: string; question_id: string | null; text: string; uncertain: boolean; interrupted: boolean; at: string | null };
type LiveOps = { transcript: LiveSeg[]; uncertain_segments: number;
  room: { status: string; end_reason: string | null; joins: number; transport: string; events: { at?: string; event?: string }[];
    telemetry: { model?: string; llm_tokens?: { prompt?: number; completion?: number }; response_latency?: { p50?: number; max?: number }; errors?: unknown[]; technical_failure?: boolean } } | null };
const TECH_END = new Set(["provider_failure", "agent_lost", "agent_error", "room_error", "agent_shutdown", "hard_stop",
  "answer_save_failed", "end_unconfirmed"]);

/** The live interview's speaker-attributed transcript and how the call went. Reviewers decide; nothing here is a score. */
function LiveTranscript({ live, highlight }: { live: LiveOps; highlight: number | null }) {
  const r = live.room;
  return (
    <Card className="space-y-3" data-testid="live-transcript">
      <SectionHeader title="Live AI interview transcript" description="Speech-to-text from a spoken interview. No audio or video was recorded; nothing about voice, accent or appearance was analysed." />
      {r?.transport === "fixture" && <p><Badge tone="warning">Test transport (scripted)</Badge></p>}
      <ol className="max-h-[28rem] space-y-1.5 overflow-y-auto text-sm">
        {live.transcript.filter((x) => x.speaker !== "system").map((x) => (
          <li key={x.seq} id={`seg-${x.seq}`} className={cn(x.speaker === "candidate" ? "rounded-md bg-surface-2 px-2 py-1" : "px-2 py-1 text-muted",
            highlight === x.seq && "ring-2 ring-info")}>
            <span className="font-medium text-foreground">{x.speaker === "candidate" ? "Candidate" : "AI interviewer"}{x.at ? <span className="tnum ml-1 text-xs font-normal text-muted">{new Date(x.at).toLocaleTimeString()}</span> : null}: </span>
            {x.text}{x.uncertain && <Badge tone="warning" className="ml-1.5">Unclear transcription</Badge>}{x.interrupted && <Badge className="ml-1.5">Interrupted</Badge>}
          </li>
        ))}
        {live.transcript.length === 0 && <li className="text-muted">Nothing was said.</li>}
      </ol>
    </Card>
  );
}

/** How reliable the transcript is and how the call went: facts for the reviewer, never part of any score. */
function TranscriptQuality({ live }: { live: LiveOps }) {
  const r = live.room, t = r?.telemetry ?? {};
  const tech = !!r?.end_reason && TECH_END.has(r.end_reason);
  const rows: [string, React.ReactNode][] = [
    ["How it ended", r ? (r.status === "ended" ? (r.end_reason ?? "ended").replaceAll("_", " ") : `call ${r.status.replaceAll("_", " ")}`) : "not started"],
    ["Joins", r ? `${r.joins}${r.joins > 1 ? " (reconnected)" : ""}` : "0"],
    ["Unclear transcription", live.uncertain_segments ? `${live.uncertain_segments} segment(s)` : "none flagged"],
    ["Interviewer response time (p50)", t.response_latency?.p50 != null ? `${t.response_latency.p50.toFixed(1)} s` : "n/a"],
    ["Interviewer model", t.model ?? "n/a"],
  ];
  return (
    <Card className="space-y-2" data-testid="transcript-quality">
      <SectionHeader title="Transcript quality" description="Technical facts about the call. They are not scored, and technical problems never count against the candidate." />
      {tech && <Callout tone="warning" title="Technical failure">The call stopped for a technical reason. This is not a fail: review what was said, or void the attempt so it doesn&apos;t count.</Callout>}
      <dl className="grid grid-cols-[auto_1fr] gap-x-4 gap-y-1 text-sm">
        {rows.map(([k, v]) => <div key={k} className="contents"><dt className="text-muted">{k}</dt><dd className={cn(k !== "Interviewer model" && "first-letter:uppercase", k === "Unclear transcription" && live.uncertain_segments ? "text-warning" : "")}>{v}</dd></div>)}
      </dl>
      {live.uncertain_segments > 0 && <p className="text-xs text-muted">Unclear lines may contain recognition errors. Don&apos;t judge wording there; the AI was told the same.</p>}
    </Card>
  );
}

/** A verbatim quote from the candidate. Clicking it shows where it was said. */
function Quote({ text, onJump }: { text: string; onJump?: (q: string) => void }) {
  if (!onJump) return <blockquote className="mt-1 border-l-2 border-info-border pl-2 text-xs">“{text}”</blockquote>;
  return (
    <button type="button" onClick={() => onJump(text)} title="Show where this was said"
      className="mt-1 block w-full border-l-2 border-info-border pl-2 text-left text-xs hover:bg-info-soft">“{text}”</button>
  );
}

type QA = { question_id: string; answered: boolean; key_points: string[]; evidence: string[]; not_covered: string[] };
type Point = { question_id: string; point: string; evidence: string[]; kind?: "not_demonstrated" | "incorrect" };
type FollowUpQ = string | { question: string; question_id: string | null; probes: string };

type Dim = { dimension: string; score: number | null; evidence: string[]; rationale: string };
type S = { id: string; expert_name: string; template: string; status: string; version?: number | null; attempt_no?: number; source?: string;
  deadline_at?: string | null; due_at?: string | null; voided_reason?: string | null;
  timing?: { duration_minutes?: number; extra_minutes?: number; finalised_by?: string; unanswered?: string[]; started_at?: string; submitted_at?: string };
  rubric?: { criterion: string; competency?: string | null; description?: string; weight?: number }[];
  questions: { id: string; prompt: string; guidance?: string; reviewer_guidance?: string; competency?: string | null; source?: string; required?: boolean }[];
  live?: LiveOps | null;
  answers: Record<string, { text?: string; transcript_source?: string; audio_id?: string; uncertain?: boolean;
    exchange?: { speaker: string; kind: string; text: string; uncertain?: boolean }[] }>; audio: { id: string; question_id: string; filename: string }[];
  evaluation: { source: string; model?: string; prompt_version?: string; dimensions: Dim[]; summary: string; unscored_questions: string[];
    dropped_unverified_evidence?: number; dropped_unsupported_items?: number; removed_non_job_text?: number; analysis_omitted?: string;
    per_question?: QA[]; strengths?: Point[]; knowledge_gaps?: Point[]; follow_up_questions?: FollowUpQ[] } | null;
  dimensions: Record<string, string>; outcome: string | null; feedback: string | null; decision_scores: Record<string, number> | null };

export default function OpsInterview({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["ops-interview", id], queryFn: () => api<S>(`/ops/interviews/${id}`) });
  const [outcome, setOutcome] = useState("passed");
  const [reason, setReason] = useState("");
  const [scores, setScores] = useState<Record<string, string>>({});
  const [highlight, setHighlight] = useState<number | null>(null);
  const [highlightQ, setHighlightQ] = useState<string | null>(null);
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
  const qLabel = (qid: string | null | undefined) => { const i = s.questions.findIndex((x) => x.id === qid); return i >= 0 ? `Q${i + 1}` : null; };
  const perQ = new Map((ev?.per_question ?? []).map((x) => [x.question_id, x]));
  // v1 follow-ups are plain text and still render; a v2 follow-up must name its question.
  const followUps = (ev?.follow_up_questions ?? []).filter((f) => typeof f === "string" || !!f.question_id);
  const aiScore = new Map((ev?.dimensions ?? []).map((d) => [d.dimension, d.score]));
  // Where a quote was said. A quote tied to a question is only looked for in that question's part of the conversation.
  // A dimension quote has no question: it links only when exactly one scored answer contains it (simulated transcripts
  // were never scored), and otherwise stays plain text rather than point at a guess.
  const scoredAnswer = (qid: string) => { const a = s.answers[qid]; return a && a.transcript_source !== "simulated" ? a.text ?? "" : ""; };
  const source = (quote: string, qid?: string): { seq?: number; q?: string } | null => {
    const qs = qid ? [qid] : s.questions.map((x) => x.id).filter((id) => scoredAnswer(id).includes(quote));
    if (qs.length !== 1) return null;
    // A transcript line is highlighted only when it is the one place in that question where the words occur; otherwise
    // the jump goes to the question, not to an occurrence that may be in a different context.
    const segs = (s.live?.transcript ?? []).filter((x) => x.speaker === "candidate" && x.question_id === qs[0] && x.text.includes(quote));
    return segs.length === 1 ? { seq: segs[0].seq, q: qs[0] } : { q: qs[0] };
  };
  const linkFor = (qid?: string) => (quote: string) => (source(quote, qid) ? (t: string) => jump(t, qid) : undefined);
  const jump = (quote: string, qid?: string) => {
    const src = source(quote, qid);
    if (src?.seq != null) {
      const seq = src.seq;
      setHighlight(seq);
      setTimeout(() => setHighlight((h) => (h === seq ? null : h)), 2500);
      document.getElementById(`seg-${seq}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
      return;
    }
    const q = src?.q;
    if (!q) return;
    setHighlightQ(q);
    setTimeout(() => setHighlightQ((h) => (h === q ? null : h)), 2500);
    document.getElementById(`q-${q}`)?.scrollIntoView({ behavior: "smooth", block: "center" });
  };
  return (
    <>
      <PageHeader title={`${s.expert_name}: ${s.template}`} subtitle={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={s.status} />{s.version && <Badge>v{s.version}</Badge>}{s.attempt_no && <Badge>Attempt {s.attempt_no}</Badge>}{s.source && <Badge>{s.source}</Badge>}<HumanDecisionBadge decided={s.status === "decided"} /></span>} />
      {s.timing?.finalised_by === "deadline" && <Callout className="mb-4" tone="info" title="Finalised at the deadline">Saved answers were submitted automatically.{s.timing.unanswered?.length ? ` Unanswered: ${s.timing.unanswered.join(", ")}.` : ""} This is not an automatic fail.</Callout>}
      {s.status === "voided" && <Callout className="mb-4" tone="neutral" title="Attempt cancelled">{s.voided_reason}</Callout>}
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="space-y-4">
          {s.live && <TranscriptQuality live={s.live} />}
          {s.live && <LiveTranscript live={s.live} highlight={highlight} />}
          {s.questions.map((qq, i) => {
            const a = s.answers[qq.id] ?? {};
            return (
              <Card key={qq.id} id={`q-${qq.id}`} className={cn("space-y-2", highlightQ === qq.id && "ring-2 ring-info")} data-testid="question-card">
                <p className="font-medium"><span className="tnum text-muted">Q{i + 1}.</span> {qq.prompt}</p>
                <p className="flex flex-wrap gap-1.5">{qq.competency && <Badge>{qq.competency}</Badge>}{qq.source === "adaptive" && <Badge tone="info">AI follow-up</Badge>}{qq.required === false && <Badge>Optional</Badge>}</p>
                {(qq.reviewer_guidance || qq.guidance) && <p className="text-xs text-muted">Reviewer guidance: {qq.reviewer_guidance || qq.guidance}</p>}
                {s.audio.filter((x) => x.question_id === qq.id).map((x) => <audio key={x.id} controls className="w-full" src={`/api/v1/interview-audio/${x.id}/download`} />)}
                {a.transcript_source === "live" && a.exchange?.length ? (
                  <ol className="space-y-1 rounded-lg bg-surface-2 p-3 text-sm" data-testid="question-exchange">
                    {a.exchange.filter((x) => x.speaker !== "system").map((x, j) => (
                      <li key={j} className={x.speaker === "candidate" ? "" : "text-muted"}>
                        <span className="font-medium text-foreground">{x.speaker === "candidate" ? "Candidate" : x.kind === "followup" ? "AI follow-up" : x.kind === "clarify" ? "AI clarification" : "AI interviewer"}: </span>
                        {x.text}{x.uncertain && <Badge tone="warning" className="ml-1.5">Unclear transcription</Badge>}
                      </li>))}
                  </ol>
                ) : null}
                {a.transcript_source === "live" && !!a.exchange?.length && !a.exchange.some((x) => x.speaker === "candidate" && x.kind === "answer" && !!x.text?.trim()) &&
                  <p className="text-sm text-muted" data-testid="question-unanswered">Asked, but not answered in the live interview</p>}
                {a.transcript_source === "live" && a.exchange?.length ? null : a.text ? <div className={`whitespace-pre-wrap rounded-lg p-3 text-sm leading-relaxed ${a.transcript_source === "simulated" ? "border border-warning-border bg-warning-soft" : "bg-surface-2"}`}>{a.transcript_source === "simulated" && <p className="mb-1.5"><Badge tone="warning">Simulated transcript, not scored</Badge></p>}{a.text}</div>
                  : <p className="text-sm text-muted">{a.transcript_source === "live" || s.live ? "Not reached in the live interview" : "No written answer"}</p>}
                {perQ.has(qq.id) && (() => { const x = perQ.get(qq.id)!; return (
                  <div className="space-y-1.5 rounded-lg border border-info-border/60 p-3 text-sm" data-testid="question-analysis">
                    <p className="flex items-center gap-1.5 text-xs font-medium text-info"><Sparkles className="size-3.5" aria-hidden />AI notes for this question (advisory: quotes are the candidate&apos;s words; check they support the note)</p>
                    {!x.answered && <p className="text-xs text-muted">The AI found no substantive answer to this question.</p>}
                    {!!x.key_points.length && <div><p className="text-xs text-muted">Key points made</p><ul className="ml-4 list-disc">{x.key_points.map((k) => <li key={k}>{k}</li>)}</ul></div>}
                    {x.evidence.map((e) => <Quote key={e} text={e} onJump={linkFor(qq.id)(e)} />)}
                    {!!x.not_covered.length && <div><p className="text-xs text-muted">Not shown in the answer</p><ul className="ml-4 list-disc text-muted">{x.not_covered.map((k) => <li key={k}>{k}</li>)}</ul></div>}
                  </div>); })()}
              </Card>
            );
          })}
        </div>
        <div className="space-y-4">
          <Card className="space-y-2">
            <SectionHeader title="AI suggestion" description="Advisory only; your decision is recorded separately."
              action={["submitted", "evaluated"].includes(s.status) && <Button size="sm" variant="secondary" loading={evaluate.isPending} onClick={() => evaluate.mutate()}><Sparkles aria-hidden />{ev ? "Re-run" : "Evaluate"}</Button>} />
            <AiWorking running={evaluate.isPending} title="Evaluating the answers" detail="Scoring each dimension separately; every quote must appear in the candidate's own words." />
            {evaluate.isPending ? null : !ev ? <p className="text-sm text-muted">Not evaluated yet. Optional: you can decide without it.</p> : (
              <>
                <AiOriginBadge origin={ev.source === "ai" ? "ai" : "fixture"} model={ev.model} label={ev.source === "ai" ? undefined : ev.source === "fixture" ? "Fixture: no scores" : "Nothing to score"} />
                {ev.summary && <p className="text-sm">{ev.summary}</p>}
                <ul className="space-y-2" data-testid="dimension-cards">{ev.dimensions.map((d) => (
                  <li key={d.dimension} className="space-y-1 rounded-lg border border-border p-2.5 text-sm" data-testid="dimension-card">
                    <div className="flex items-center justify-between gap-2"><span className="font-medium first-letter:uppercase">{d.dimension.replaceAll("_", " ")}</span>
                      {d.score == null ? <Badge>No basis to score</Badge> : <span className="flex items-center gap-1.5" aria-label={`${d.score} of 5`}>{[1, 2, 3, 4, 5].map((n) => <span key={n} aria-hidden className={`h-1.5 w-3 rounded-full ${n <= d.score! ? "bg-info" : "bg-surface-3"}`} />)}<span className="tnum ml-1 text-xs font-semibold">{d.score}/5</span></span>}</div>
                    {s.dimensions[d.dimension] && <p className="text-xs text-muted">{s.dimensions[d.dimension]}</p>}
                    {d.evidence.map((x) => <Quote key={x} text={x} onJump={linkFor()(x)} />)}
                    {d.rationale && <p className="text-xs">{d.rationale}</p>}
                  </li>
                ))}</ul>
                {!!ev.unscored_questions.length && <p className="text-xs text-muted">Not scored: {ev.unscored_questions.map((x) => qLabel(x) ?? x).join(", ")} (not reached, recordings or no text)</p>}
                {!!ev.dropped_unverified_evidence && <p className="text-xs text-warning">{ev.dropped_unverified_evidence} quote(s) dropped: not found in the candidate&apos;s words.</p>}
                {!!ev.dropped_unsupported_items && <p className="text-xs text-warning">{ev.dropped_unsupported_items} unsupported point(s) dropped (no verifiable quote or unknown question).</p>}
                {ev.analysis_omitted && <p className="text-xs text-warning">{ev.analysis_omitted}</p>}
                {!!ev.removed_non_job_text && <p className="text-xs text-warning">{ev.removed_non_job_text} remark(s) removed: they were about the person, not the answer.</p>}
                <p className="text-xs text-muted" data-testid="content-limit">Scored from the transcript text only: no audio, video or camera image is sent to the AI. Remarks about the person are removed by a word filter after the AI writes them, which can miss a paraphrase and can&apos;t show whether such a view affected a score, so check every note and score against the answer.</p>
                <p className="text-xs text-muted" data-testid="advice-limit">Advisory. Each quote is checked to be the candidate&apos;s own words for that question, but not that it supports the note next to it. Read the answer before relying on a note.</p>
              </>
            )}
          </Card>
          {ev && (!!ev.strengths?.length || !!ev.knowledge_gaps?.length || !!followUps.length) && (
            <Card className="space-y-3" data-testid="analysis-points">
              <SectionHeader title="Strengths, gaps and follow-ups" description="AI suggestions with the candidate's own words as evidence. Check them against the transcript." />
              {!!ev.strengths?.length && <div className="space-y-1.5"><h3 className="flex items-center gap-1.5 text-sm font-medium"><CheckCircle2 className="size-4 text-success" aria-hidden />Strengths</h3>
                <ul className="space-y-2 text-sm">{ev.strengths.map((x, i) => <li key={i}><span className="mr-1 text-xs text-muted">{qLabel(x.question_id)}</span>{x.point}{x.evidence.map((e) => <Quote key={e} text={e} onJump={linkFor(x.question_id)(e)} />)}</li>)}</ul></div>}
              {!!ev.knowledge_gaps?.length && <div className="space-y-1.5"><h3 className="flex items-center gap-1.5 text-sm font-medium"><AlertTriangle className="size-4 text-warning" aria-hidden />Knowledge gaps</h3>
                <ul className="space-y-2 text-sm">{ev.knowledge_gaps.map((x, i) => <li key={i}><span className="mr-1 text-xs text-muted">{qLabel(x.question_id)}</span>
                  <Badge tone={x.kind === "incorrect" ? "warning" : "neutral"} className="mr-1">{x.kind === "incorrect" ? "Incorrect statement" : "Not demonstrated"}</Badge>{x.point}
                  {x.evidence.map((e) => <Quote key={e} text={e} onJump={linkFor(x.question_id)(e)} />)}</li>)}</ul>
                <p className="text-xs text-muted">&quot;Not demonstrated&quot; means the answer didn&apos;t show it, not that the candidate doesn&apos;t know it.</p></div>}
              {!!followUps.length && <div className="space-y-1.5"><h3 className="flex items-center gap-1.5 text-sm font-medium"><MessageSquareQuote className="size-4 text-info" aria-hidden />Suggested follow-up questions</h3>
                <ol className="ml-4 list-decimal space-y-1.5 text-sm">{followUps.map((f, i) => typeof f === "string" ? <li key={i}>{f}</li> : (
                  <li key={i}>{f.question}{(f.question_id || f.probes) && <span className="block text-xs text-muted">{qLabel(f.question_id) ? `${qLabel(f.question_id)}: ` : ""}{f.probes}</span>}</li>))}</ol></div>}
            </Card>
          )}
          <Card className="space-y-2">
            <SectionHeader title="Your decision" />
            {s.status === "decided" ? <Callout tone="success" title={<span className="flex items-center gap-2">Decision recorded <StatusBadge status={s.outcome ?? ""} /></span>}>{s.feedback}</Callout> : ["submitted", "evaluated"].includes(s.status) ? (
              <>
                {Object.entries(s.dimensions).map(([k, help]) => <Field key={k} label={<span className="first-letter:uppercase">{k.replaceAll("_", " ")}{aiScore.get(k) != null && <span className="ml-1.5 text-xs font-normal text-info">AI suggested {aiScore.get(k)}/5</span>}</span>} htmlFor={k} hint={help}><Input id={k} type="number" min={1} max={5} value={scores[k] ?? ""} onChange={(e) => setScores({ ...scores, [k]: e.target.value })} /></Field>)}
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
