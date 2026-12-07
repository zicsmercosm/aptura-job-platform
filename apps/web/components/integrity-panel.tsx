"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Info, Sparkles } from "lucide-react";
import { AiWorking } from "@/components/ai";
import { Badge, Button, Callout, Card, ErrorBox, SectionHeader, Select, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

export type Signal = {
  id: string; subject_type: "attempt" | "proposal"; subject_id: string; kind: string; kind_label: string; summary: string;
  status: string; source: string; details: Record<string, unknown>; visible_to_expert: boolean; expert_response: string | null;
  decision_reason: string | null; created_at: string; expert_id: string;
};
export type DetectorStatus = { provider: string; status: string; simulated: boolean; note: string };

function SignalRow({ s, refresh }: { s: Signal; refresh: () => void }) {
  const [decision, setDecision] = useState<"dismissed" | "confirmed_violation">("dismissed");
  const [reason, setReason] = useState("");
  const share = useMutation({ mutationFn: () => post(`/ops/integrity/signals/${s.id}/share`), onSuccess: refresh });
  const decide = useMutation({ mutationFn: (d: string) => post(`/ops/integrity/signals/${s.id}/decide`, { decision: d, reason }), onSuccess: () => { setReason(""); refresh(); } });
  // Dismissed is final. A confirmed violation can still be overturned (dismissed with a reason), e.g. after an appeal.
  const closed = s.status === "dismissed";
  const confirmed = s.status === "confirmed_violation";
  return (
    <div className={`space-y-2 rounded-lg border p-3 text-sm ${confirmed ? "border-danger-border" : "border-border"}`}>
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-medium">{s.kind_label}</span><StatusBadge status={s.status} />
        {!confirmed && s.status !== "dismissed" && <Badge tone="info"><Info className="size-3" aria-hidden />Signal, not a finding</Badge>}
        <Badge>{s.source}</Badge>{s.details?.simulated === true && <Badge tone="warning">Simulated</Badge>}
        <span className="text-xs text-muted">{dateTime(s.created_at)}</span>
      </div>
      <p className="whitespace-pre-wrap">{s.summary}</p>
      {s.kind !== "follow_up" && Object.keys(s.details ?? {}).length > 0 && (
        <details><summary className="cursor-pointer text-xs text-muted">Evidence (ops only)</summary><pre className="mt-1 overflow-x-auto text-xs">{JSON.stringify(s.details, null, 2)}</pre></details>
      )}
      {s.expert_response && <p className="rounded-md border-l-2 border-info-border bg-surface-2 p-2"><span className="font-medium">Expert&apos;s response: </span>{s.expert_response}</p>}
      {s.decision_reason && <p className="rounded-md bg-surface-2 p-2"><span className="font-medium">Reviewer decision: </span>{s.decision_reason}</p>}
      {s.status === "open" && <Button size="sm" variant="secondary" loading={share.isPending} onClick={() => share.mutate()}>Share with expert</Button>}
      {!closed && (
        <div className="flex flex-wrap items-end gap-2">
          <Select aria-label="Decision" value={decision} onChange={(e) => setDecision(e.target.value as typeof decision)}>
            <option value="dismissed">{confirmed ? "Overturn: dismiss" : "Dismiss (no issue)"}</option>
            {!confirmed && <option value="confirmed_violation" disabled={s.status === "open"}>Confirm violation{s.status === "open" ? " (share first)" : ""}</option>}
          </Select>
          <Textarea rows={2} className="min-w-64 flex-1" aria-label="Reason" placeholder="Reason (required, 10+ characters)" value={reason} onChange={(e) => setReason(e.target.value)} />
          <Button size="sm" variant={decision === "confirmed_violation" && !confirmed ? "danger" : "primary"} disabled={reason.trim().length < 10} loading={decide.isPending} onClick={() => decide.mutate(confirmed ? "dismissed" : decision)}>Record decision</Button>
        </div>
      )}
      <ErrorBox error={share.error || decide.error} />
    </div>
  );
}

/** Integrity review for one submission: signals, the detector status, notes and AI-suggested follow-up questions. */
export function IntegrityPanel({ subjectType, subjectId }: { subjectType: "attempt" | "proposal"; subjectId: string }) {
  const qc = useQueryClient();
  const key = ["integrity", subjectType, subjectId];
  const q = useQuery({ queryKey: key, queryFn: () => api<{ detector: DetectorStatus; signals: Signal[] }>(`/ops/integrity/${subjectType}/${subjectId}`) });
  const refresh = () => qc.invalidateQueries({ queryKey: key });
  const [note, setNote] = useState("");
  const [questions, setQuestions] = useState("");
  const [aiSuggested, setAiSuggested] = useState(false);
  const addNote = useMutation({ mutationFn: () => post(`/ops/integrity/${subjectType}/${subjectId}/notes`, { text: note }), onSuccess: () => { setNote(""); refresh(); } });
  const suggest = useMutation({
    mutationFn: () => post<{ questions: string[]; note: string; provider: string }>(`/ops/integrity/${subjectType}/${subjectId}/followups/suggest`),
    onSuccess: (r) => { setQuestions(r.questions.join("\n")); setAiSuggested(true); toast.message(r.note); },
  });
  const send = useMutation({
    mutationFn: () => post(`/ops/integrity/${subjectType}/${subjectId}/followups`, { questions: questions.split("\n").filter((x) => x.trim()), ai_suggested: aiSuggested }),
    onSuccess: () => { setQuestions(""); setAiSuggested(false); refresh(); toast.success("Sent to the expert"); },
  });
  const d = q.data?.detector;
  return (
    <Card className="space-y-3">
      <SectionHeader title="Integrity review" action={d && <Badge tone={d.status === "not_checked" ? "neutral" : "warning"}>AI-content detector: {d.status === "not_checked" ? "not checked" : d.provider}{d.simulated ? " (simulated)" : ""}</Badge>} />
      <Callout tone="neutral">Signals are prompts for review, never proof. Nothing here changes a score, status or ranking; there is no combined score. Confirm a violation only after the expert has seen the finding.</Callout>
      <ErrorBox error={q.error} />
      {(q.data?.signals ?? []).length === 0 ? <p className="text-sm text-muted">No signals.</p> : q.data!.signals.map((s) => <SignalRow key={s.id} s={s} refresh={refresh} />)}
      <div className="grid gap-3 md:grid-cols-2">
        <div className="space-y-2">
          <Textarea rows={3} aria-label="Reviewer note" placeholder="Internal reviewer note" disabled={addNote.isPending} value={note} onChange={(e) => setNote(e.target.value)} />
          <Button size="sm" variant="secondary" disabled={note.trim().length < 3} loading={addNote.isPending} onClick={() => addNote.mutate()}>Add note</Button>
        </div>
        <div className="space-y-2">
          <Textarea rows={3} aria-label="Follow-up questions" placeholder="Follow-up questions for the expert, one per line" disabled={suggest.isPending || send.isPending} value={questions} onChange={(e) => { setQuestions(e.target.value); }} />
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" loading={suggest.isPending} disabled={send.isPending} onClick={() => suggest.mutate()}><Sparkles className="size-4" aria-hidden />Suggest questions (AI)</Button>
            <Button size="sm" disabled={!questions.trim()} loading={send.isPending} onClick={() => send.mutate()}>Send to expert</Button>
          </div>
          <AiWorking running={suggest.isPending} title="Drafting follow-up questions" detail="Professional verification questions based on this submission. You edit and send them." />
          {aiSuggested && <Badge tone="info"><Sparkles className="size-3" aria-hidden />AI-suggested: edit before sending</Badge>}
        </div>
      </div>
      <ErrorBox error={addNote.error || suggest.error || send.error} />
    </Card>
  );
}
