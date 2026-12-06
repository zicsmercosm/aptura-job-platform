"use client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { Badge, Button, ErrorBox, Modal, StatusBadge } from "@/components/ui";
import { api, ApiError, post } from "@/lib/api";

type Policy = { assessment: string; version: number; instructions: string; deliverables: string[]; policy_text: string;
  reference_files: { id: string; filename: string }[] };

type StepLike = {
  requirement_id: string; name: string; status: string; carried_over: boolean;
  attempts_used?: number; max_attempts?: number; time_limit_minutes?: number | null; passing_score?: number;
  latest_attempt?: { id: string; status: string; final_score: number | null } | null; score?: number | null;
};

/** One assessment step with the right action: start, resume, waiting, or result. */
export function StepRow({ step, canStart = true }: { step: StepLike; canStart?: boolean }) {
  const router = useRouter();
  const [policy, setPolicy] = useState<Policy | null>(null);
  const [agreed, setAgreed] = useState(false);
  const start = useMutation({
    mutationFn: (ack: boolean) => post<{ id: string }>(`/assessment-requirements/${step.requirement_id}/start`, { acknowledge_policy: ack }),
    onSuccess: (a) => router.push(`/expert/assessments/${a.id}`),
    onError: async (e) => {
      // Versions with candidate rules must be acknowledged first: show them, then start with the acknowledgement.
      if (e instanceof ApiError && e.code === "acknowledgement_required") {
        setPolicy(await api<Policy>(`/assessment-requirements/${step.requirement_id}/policy`));
        start.reset();
      }
    },
  });
  const la = step.latest_attempt;
  const left = step.max_attempts !== undefined ? step.max_attempts - (step.attempts_used ?? 0) : undefined;
  const waiting = la && ["submitted", "grading", "auto_graded", "awaiting_review", "grading_failed"].includes(la.status);
  const inProgress = la?.status === "in_progress";
  const score = la?.final_score ?? step.score;
  return (
    <div className="flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border p-4">
      <div>
        <p className="font-medium">{step.name}</p>
        <p className="text-sm text-muted">
          {step.carried_over ? <Badge tone="success">Carried over from a previous pass</Badge> : (
            <>
              {step.time_limit_minutes ? `${step.time_limit_minutes} min · ` : ""}
              {step.passing_score !== undefined ? `Pass mark ${step.passing_score}%` : ""}
              {left !== undefined && (step.status === "pending" || step.status === "expired") ? ` · ${left} attempt${left === 1 ? "" : "s"} left` : ""}
              {score !== null && score !== undefined && ` · Score ${score}%`}
            </>
          )}
        </p>
      </div>
      <div className="flex items-center gap-2">
        {waiting ? <Badge tone="warning">Being reviewed</Badge> : <StatusBadge status={step.status} />}
        {canStart && (step.status === "pending" || step.status === "expired") && !waiting && (inProgress || left === undefined || left > 0) && (
          <Button size="sm" loading={start.isPending} onClick={() => start.mutate(false)}>
            {inProgress ? "Resume" : la || step.status === "expired" ? "Retake" : "Start"}
          </Button>
        )}
      </div>
      {start.error && <div className="w-full"><ErrorBox error={start.error} /></div>}
      <Modal open={!!policy} onClose={() => setPolicy(null)} title={`Before you start: ${policy?.assessment ?? ""}`}>
        {policy && (
          <div className="space-y-3 text-sm">
            {policy.instructions && <p>{policy.instructions}</p>}
            {policy.deliverables.length > 0 && <div><p className="font-medium">You will submit</p><ul className="list-disc pl-5">{policy.deliverables.map((d) => <li key={d}>{d}</li>)}</ul></div>}
            <pre className="whitespace-pre-wrap rounded-lg bg-surface-2 p-3 font-sans">{policy.policy_text}</pre>
            {policy.reference_files.length > 0 && <p>Reference files: {policy.reference_files.map((f) => <a key={f.id} className="mr-2 text-primary underline" href={`/api/v1/assessment-files/${f.id}/download`}>{f.filename}</a>)}</p>}
            <p className="text-muted">Need an adjustment (extra time, another format)? <a className="text-primary underline" href={`/expert/support?category=assessment_adjustment&assessment_requirement_id=${step.requirement_id}`}>Ask Support</a> before starting.</p>
            <label className="flex items-center gap-2"><input type="checkbox" checked={agreed} onChange={(e) => setAgreed(e.target.checked)} /> I have read these rules (version {policy.version})</label>
            <Button disabled={!agreed} loading={start.isPending} onClick={() => start.mutate(true)}>Start assessment</Button>
          </div>
        )}
      </Modal>
    </div>
  );
}
