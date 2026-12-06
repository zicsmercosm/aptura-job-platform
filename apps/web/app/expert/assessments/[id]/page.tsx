"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Clock } from "lucide-react";
import { useRouter } from "next/navigation";
import { use, useEffect, useMemo, useState } from "react";
import { Badge, Button, Card, ErrorBox, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type Q = { id: string; type: "mcq" | "multi_select" | "short_text" | "long_text"; prompt: string; points: number; options?: { id: string; text: string }[]; criteria?: string[]; max_words?: number | null };
type Attempt = {
  id: string; assessment: string; instructions: string; status: string; attempt_no: number; max_attempts: number;
  deadline_at: string | null; server_now: string; questions: Q[]; answers: Record<string, string | string[]>;
  final_score: number | null; passing_score: number; feedback: string[];
};

function useCountdown(deadline: string | null, serverNow: string | undefined) {
  const offset = useMemo(() => (serverNow ? new Date(serverNow).getTime() - Date.now() : 0), [serverNow]);
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!deadline) return;
    const tick = () => setLeft(Math.max(0, new Date(deadline).getTime() - (Date.now() + offset)));
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [deadline, offset]);
  return left;
}

export default function TakeAssessment({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const { data: a, isLoading, error } = useQuery({
    queryKey: ["attempt", id], queryFn: () => api<Attempt>(`/me/attempts/${id}`),
    refetchInterval: (q) => (q.state.data && q.state.data.status !== "in_progress" && !["passed", "failed"].includes(q.state.data.status) ? 3000 : false),
  });
  const storageKey = `attempt-${id}`;
  const [answers, setAnswers] = useState<Record<string, string | string[]>>({});
  useEffect(() => {
    if (!a) return;
    const saved = typeof window !== "undefined" ? localStorage.getItem(storageKey) : null;
    setAnswers(saved ? JSON.parse(saved) : a.answers ?? {});
  }, [a?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (Object.keys(answers).length) localStorage.setItem(storageKey, JSON.stringify(answers)); }, [answers, storageKey]);
  const left = useCountdown(a?.deadline_at ?? null, a?.server_now);
  const submit = useMutation({
    mutationFn: () => post<Attempt>(`/me/attempts/${id}/submit`, { answers }),
    onSuccess: (res) => { localStorage.removeItem(storageKey); qc.setQueryData(["attempt", id], res); qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "attempt" }); },
  });
  useEffect(() => { if (left === 0 && a?.status === "in_progress" && !submit.isPending) submit.mutate(); }, [left]); // eslint-disable-line react-hooks/exhaustive-deps

  if (isLoading) return <Spinner />;
  if (!a) return <ErrorBox error={error} />;
  const set = (qid: string, v: string | string[]) => setAnswers((prev) => ({ ...prev, [qid]: v }));
  const answered = a.questions.filter((q) => { const v = answers[q.id]; return Array.isArray(v) ? v.length > 0 : !!v?.toString().trim(); }).length;

  if (a.status !== "in_progress") {
    const decided = ["passed", "failed"].includes(a.status);
    return (
      <>
        <PageHeader title={a.assessment} subtitle={`Attempt ${a.attempt_no} of ${a.max_attempts}`} actions={<StatusBadge status={decided ? a.status : "submitted"} />} />
        <Card>
          {decided ? (
            <>
              <p className="text-3xl font-semibold">{a.final_score}%</p>
              <p className="mt-1 text-sm text-muted">Pass mark {a.passing_score}%. {a.status === "passed" ? "Well done – this result carries over to future jobs that use this assessment." : a.attempt_no < a.max_attempts ? "You can retake it from your application." : "You have used all attempts."}</p>
              {a.feedback.length > 0 && <div className="mt-4 space-y-2">{a.feedback.map((f, i) => <p key={i} className="rounded-lg bg-surface-2 p-3 text-sm">{f}</p>)}</div>}
            </>
          ) : (
            <p className="text-sm">Submitted. Your written answers are being reviewed; you&apos;ll get a notification with the result.</p>
          )}
          <Button className="mt-5" variant="secondary" onClick={() => router.push("/expert/applications")}>Back to applications</Button>
        </Card>
      </>
    );
  }

  return (
    <>
      <PageHeader title={a.assessment} subtitle={`Attempt ${a.attempt_no} of ${a.max_attempts} · pass mark ${a.passing_score}%`}
        actions={left !== null && (
          <Badge tone={left < 120_000 ? "danger" : "info"} className="text-sm"><Clock className="size-4" />{Math.floor(left / 60000)}:{String(Math.floor((left % 60000) / 1000)).padStart(2, "0")} left</Badge>
        )} />
      {a.instructions && <Card className="mb-4 text-sm">{a.instructions}</Card>}
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); submit.mutate(); }}>
        {a.questions.map((q, i) => (
          <Card key={q.id}>
            <fieldset>
              <legend className="mb-3 font-medium"><span className="text-muted">{i + 1}.</span> {q.prompt}</legend>
              {q.type === "mcq" && q.options?.map((o) => (
                <label key={o.id} className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-2 hover:bg-surface-2">
                  <input type="radio" name={q.id} value={o.id} checked={answers[q.id] === o.id} onChange={() => set(q.id, o.id)} />
                  <span className="text-sm">{o.text}</span>
                </label>
              ))}
              {q.type === "multi_select" && (
                <>
                  <p className="mb-2 text-xs text-muted">Select all that apply</p>
                  {q.options?.map((o) => {
                    const cur = (answers[q.id] as string[] | undefined) ?? [];
                    return (
                      <label key={o.id} className="flex cursor-pointer items-center gap-3 rounded-lg px-2 py-2 hover:bg-surface-2">
                        <input type="checkbox" checked={cur.includes(o.id)} onChange={(e) => set(q.id, e.target.checked ? [...cur, o.id] : cur.filter((x) => x !== o.id))} />
                        <span className="text-sm">{o.text}</span>
                      </label>
                    );
                  })}
                </>
              )}
              {(q.type === "short_text" || q.type === "long_text") && (
                <>
                  {q.criteria && q.criteria.length > 0 && <p className="mb-2 text-xs text-muted">Assessed on: {q.criteria.join(", ")}</p>}
                  <Textarea aria-label={`Answer to question ${i + 1}`} rows={q.type === "long_text" ? 8 : 3} value={(answers[q.id] as string) ?? ""} maxLength={20000} onChange={(e) => set(q.id, e.target.value)} />
                </>
              )}
            </fieldset>
          </Card>
        ))}
        <ErrorBox error={submit.error} />
        <div className="flex items-center justify-between">
          <p className="text-sm text-muted">{answered} of {a.questions.length} answered · answers are saved on this device</p>
          <Button type="submit" loading={submit.isPending}>Submit answers</Button>
        </div>
      </form>
    </>
  );
}
