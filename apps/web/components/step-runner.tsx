"use client";
import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { Badge, Button, ErrorBox, StatusBadge } from "@/components/ui";
import { post } from "@/lib/api";

type StepLike = {
  requirement_id: string; name: string; status: string; carried_over: boolean;
  attempts_used?: number; max_attempts?: number; time_limit_minutes?: number | null; passing_score?: number;
  latest_attempt?: { id: string; status: string; final_score: number | null } | null; score?: number | null;
};

/** One assessment step with the right action: start, resume, waiting, or result. */
export function StepRow({ step, canStart = true }: { step: StepLike; canStart?: boolean }) {
  const router = useRouter();
  const start = useMutation({
    mutationFn: () => post<{ id: string }>(`/assessment-requirements/${step.requirement_id}/start`),
    onSuccess: (a) => router.push(`/expert/assessments/${a.id}`),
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
          <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>
            {inProgress ? "Resume" : la || step.status === "expired" ? "Retake" : "Start"}
          </Button>
        )}
      </div>
      {start.error && <div className="w-full"><ErrorBox error={start.error} /></div>}
    </div>
  );
}
