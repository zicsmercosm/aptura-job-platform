"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Cpu } from "lucide-react";
import { use, useState } from "react";
import { toast } from "sonner";
import { AiOriginBadge, AiWorking, HumanDecisionBadge } from "@/components/ai";
import { IntegrityPanel } from "@/components/integrity-panel";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, PageHeader, PageSkeleton, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type F = { id: string; filename: string; size_bytes: number; question_id?: string };
type Q = { id: string; type: string; prompt: string; points: number; correct_value?: number; tolerance?: number; options?: { id: string; text: string }[]; correct?: string[]; rubric?: { criterion: string; weight: number; guidance: string }[] };
type B = { question_id: string; points: number; earned: number | null; percent?: number; correct?: boolean; criteria?: { criterion: string; score: number; evidence: string }[]; feedback?: string | null };
type Attempt = {
  id: string; expert_id: string; expert_name: string; assessment: string; version: number; attempt_no: number; max_attempts: number;
  status: string; auto_score: number | null; final_score: number | null; passing_score: number; grading_source: string | null;
  grading_model: string | null; submitted_at: string | null; decision_reason: string | null; decided_by_name?: string | null; decision_source?: "person" | "automatic" | null;
  questions: Q[]; answers: Record<string, string | string[] | number>; breakdown: B[] | null;
  definition_id: string; version_id: string; late: boolean; files: F[]; reference_files: F[]; grants: { reason: string; at: string }[];
  draft_private?: boolean;
};

const API = "/api/v1";
function FileLink({ f, kind }: { f: F; kind: "attempt" | "assessment" }) {
  return <a className="text-primary hover:underline" href={`${API}/${kind}-files/${f.id}/download`}>{f.filename}</a>;
}

const DONE = ["passed", "failed"];

export default function ReviewAttempt({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const { data: a, isLoading, error } = useQuery({ queryKey: ["attempt", id], queryFn: () => api<Attempt>(`/ops/attempts/${id}`), refetchInterval: (q) => (q.state.data?.status === "grading" ? 2000 : false) });
  const [score, setScore] = useState<string>("");
  const [reason, setReason] = useState("");
  const [grantReason, setGrantReason] = useState("");
  const grant = useMutation({
    mutationFn: () => post(`/ops/experts/${a!.expert_id}/assessment-versions/${a!.version_id}/grant-attempt`, { reason: grantReason }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["attempt", id] }); setGrantReason(""); toast.success("Extra attempt granted"); },
    onError: (e) => toast.error((e as Error).message),
  });
  const review = useMutation({
    mutationFn: (outcome: "passed" | "failed") => post<Attempt>(`/ops/attempts/${id}/review`, { outcome, final_score: score === "" ? null : Number(score), reason: reason || null }),
    onSuccess: (r) => { qc.setQueryData(["attempt", id], r); qc.invalidateQueries({ queryKey: ["reviews"] }); toast.success(`Marked ${r.status}`); router.push("/ops/reviews"); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (isLoading) return <PageSkeleton label="Loading attempt" rows={2} />;
  if (error || !a) return <ErrorBox error={error} />;

  const suggested = a.auto_score;
  const recommended = suggested == null ? null : suggested >= a.passing_score ? "passed" : "failed";
  const needsReason = (o: "passed" | "failed") => (recommended != null && recommended !== o) || (score !== "" && suggested != null && Number(score) !== suggested);
  const overriding = needsReason("passed") || needsReason("failed");
  const blocked = (o: "passed" | "failed") => (suggested == null && score === "") || (needsReason(o) && !reason.trim());
  const byQ = Object.fromEntries((a.breakdown ?? []).map((b) => [b.question_id, b]));

  return (
    <>
      <PageHeader
        title={`${a.assessment} v${a.version}`}
        subtitle={<span className="flex flex-wrap items-center gap-2"><Link className="text-primary hover:underline" href={`/ops/experts/${a.expert_id}`}>{a.expert_name}</Link> · attempt {a.attempt_no} of {a.max_attempts} · submitted {dateTime(a.submitted_at)} <StatusBadge status={a.status} /></span>}
      />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_320px]">
        <div className="space-y-4">
          {a.draft_private && <Callout tone="neutral">This attempt hasn&apos;t been submitted. Its answers and uploads are the expert&apos;s private draft and are shown once they submit.</Callout>}
          {a.questions.map((q, i) => {
            const b = byQ[q.id];
            const ans = a.answers?.[q.id];
            return (
              <Card key={q.id}>
                <div className="flex items-start justify-between gap-3">
                  <p className="font-medium">Q{i + 1}. {q.prompt}</p>
                  <Badge className="tnum" tone={b?.earned == null ? "warning" : b.earned >= q.points ? "success" : b.earned > 0 ? "warning" : "danger"}>{b?.earned ?? "?"} / {q.points}</Badge>
                </div>
                {q.options?.length ? (
                  <ul className="mt-3 space-y-1 text-sm">
                    {q.options.map((o) => {
                      const chosen = Array.isArray(ans) ? ans.includes(o.id) : ans === o.id;
                      const right = q.correct?.includes(o.id);
                      return <li key={o.id} className={`rounded-md px-2 py-1 ${chosen ? (right ? "bg-success-soft" : "bg-danger-soft") : right ? "border border-success/40" : ""}`}>{chosen ? "● " : "○ "}{o.text}{right && <span className="ml-2 text-xs text-success">correct</span>}</li>;
                    })}
                  </ul>
                ) : (
                  <>
                    {q.type === "file" ? (
                      <ul className="mt-3 space-y-1 text-sm">
                        {a.files.filter((f) => f.question_id === q.id).map((f) => <li key={f.id}><FileLink f={f} kind="attempt" /> <span className="text-xs text-muted">{Math.ceil(f.size_bytes / 1024)} KB · {f.id === ans ? "submitted" : "earlier upload"}</span></li>)}
                        {!a.files.some((f) => f.question_id === q.id) && <li className="text-muted">No file uploaded</li>}
                        <li className="text-xs text-muted">Files are reviewed by a person and never sent to the AI model.</li>
                      </ul>
                    ) : q.type === "url" ? (
                      <div className="mt-3 text-sm">{ans ? <a className="break-all text-primary hover:underline" href={String(ans)} target="_blank" rel="noopener noreferrer nofollow">{String(ans)}</a> : <span className="text-muted">No answer</span>} <span className="text-xs text-muted">(opened by a person, not fetched by AI)</span></div>
                    ) : q.type === "numeric" ? (
                      <div className="mt-3 text-sm">Answer <span className="font-semibold">{ans ?? "–"}</span>{q.correct_value != null && <span className="text-muted"> · expected {q.correct_value}{q.tolerance ? ` ± ${q.tolerance}` : ""}</span>}</div>
                    ) : (
                      <div className="mt-3 whitespace-pre-wrap rounded-lg bg-surface-2 p-3 text-sm">{(ans as string) || <span className="text-muted">No answer</span>}</div>
                    )}
                    {q.rubric && <div className="mt-3 text-sm">
                      <div className="mb-2 flex flex-wrap items-center gap-2"><p className="text-xs font-semibold uppercase tracking-wide text-muted">Rubric</p>{b?.criteria?.length ? <AiOriginBadge origin={a.grading_source === "ai" || a.grading_source === "ai_assisted" ? "ai" : a.grading_source} model={a.grading_model} label="AI-suggested marks" /> : a.final_score != null || DONE.includes(a.status) ? <Badge>No AI marks</Badge> : <Badge>Not yet graded</Badge>}</div>
                      <ul className="space-y-1.5">
                        {q.rubric.map((c) => {
                          const s = b?.criteria?.find((x) => x.criterion === c.criterion);
                          return <li key={c.criterion} className="rounded-md border border-border p-2.5"><div className="flex justify-between gap-3"><span className="font-medium">{c.criterion} <span className="tnum text-xs text-muted">×{c.weight}</span></span>{s && <span className="tnum font-semibold">{s.score}%</span>}</div>{c.guidance && <p className="mt-0.5 text-xs text-muted">{c.guidance}</p>}{s?.evidence && <blockquote className="mt-1.5 border-l-2 border-info-border pl-2 text-xs text-foreground"><span className="sr-only">Evidence quoted from the answer: </span>“{s.evidence}”</blockquote>}</li>;
                        })}
                      </ul>
                      {b?.feedback && <p className="mt-2 text-sm"><span className="font-medium">Feedback:</span> {b.feedback}</p>}
                    </div>}
                  </>
                )}
              </Card>
            );
          })}
        </div>
        <Card className="h-fit space-y-4 lg:sticky lg:top-20">
          <div>
            <p className="text-sm text-muted">Suggested score</p>
            <p className="tnum text-3xl font-semibold tracking-tight">{suggested != null ? `${suggested}%` : "–"}</p>
            <div className="my-2 flex flex-wrap gap-1.5">
              {a.grading_source && <AiOriginBadge origin={a.grading_source === "ai" || a.grading_source === "ai_assisted" ? "ai" : a.grading_source} model={a.grading_model} label={a.grading_source === "deterministic" ? "Auto-marked" : undefined} />}
              {/* Attribution is shown only when the API states it; an older API without decision_source shows "unknown". */}
              {a.decision_source === "person" ? <HumanDecisionBadge decided by={a.decided_by_name ?? undefined} />
                : a.decision_source === "automatic" ? <Badge><Cpu className="size-3" aria-hidden />Automatic result</Badge>
                : DONE.includes(a.status) ? <Badge>Decided (attribution unknown)</Badge>
                : <HumanDecisionBadge decided={false} />}
            </div>
            <p className="text-xs text-muted">Pass mark {a.passing_score}% · {a.grading_source === "deterministic" ? "auto-marked quiz" : a.grading_source === "ai" ? "AI-suggested, needs your decision" : a.grading_source === "ai_assisted" ? "AI-suggested for written answers; practical items need your marks" : "needs manual grading"}</p>
            {a.late && <Badge tone="warning">Submitted after the deadline</Badge>}
          </div>
          {a.reference_files.length > 0 && <div className="text-sm"><p className="text-xs font-semibold uppercase text-muted">Reference files</p>{a.reference_files.map((f) => <div key={f.id}><FileLink f={f} kind="assessment" /></div>)}</div>}
          {DONE.includes(a.status) ? (
            <div className="rounded-lg bg-surface-2 p-3 text-sm"><p>Final score <span className="tnum font-semibold">{a.final_score}%</span></p>{a.decision_reason && <p className="mt-1 text-muted">{a.decision_reason}</p>}</div>
          ) : a.status === "grading" ? <AiWorking title="Grading written answers" detail="The model scores each rubric criterion and must quote the answer as evidence. You make the decision." /> : (
            <>
              <Field label="Final score (%)" htmlFor="score" hint={suggested != null ? "Leave blank to accept the suggestion" : "Required when no score was suggested"}>
                <Input id="score" type="number" min={0} max={100} value={score} onChange={(e) => setScore(e.target.value)} placeholder={suggested != null ? String(suggested) : ""} />
              </Field>
              <Field label={overriding ? "Reason (required for override)" : "Note (optional)"} htmlFor="note"><Textarea id="note" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} /></Field>
              <div className="flex gap-2">
                <Button variant="success" className="flex-1" loading={review.isPending} disabled={blocked("passed")} onClick={() => review.mutate("passed")} data-testid="review-pass">Pass</Button>
                <Button variant="danger" className="flex-1" loading={review.isPending} disabled={blocked("failed")} onClick={() => review.mutate("failed")}>Fail</Button>
              </div>
              <p className="text-xs text-muted">Passing or failing against the score's direction counts as an override and needs a reason.</p>
            </>
          )}
          {(a.status === "failed" || a.status === "passed") && (
            <div className="space-y-2 border-t border-border pt-3" data-testid="grant-attempt">
              <p className="text-sm font-medium">Grant an extra attempt</p>
              <p className="text-xs text-muted">Allowed {a.max_attempts} attempt(s). Earlier attempts stay on record; the grant is audited.</p>
              {a.grants.map((g) => <p key={g.at} className="text-xs text-muted">Granted {dateTime(g.at)}: {g.reason}</p>)}
              <Textarea rows={2} placeholder="Reason (at least 10 characters), e.g. approved adjustment" value={grantReason} onChange={(e) => setGrantReason(e.target.value)} />
              <Button variant="secondary" className="w-full" loading={grant.isPending} disabled={grantReason.trim().length < 10} onClick={() => grant.mutate()}>Grant attempt</Button>
            </div>
          )}
        </Card>
      </div>
      {a.submitted_at && <div className="mt-6"><IntegrityPanel subjectType="attempt" subjectId={a.id} /></div>}
    </>
  );
}
