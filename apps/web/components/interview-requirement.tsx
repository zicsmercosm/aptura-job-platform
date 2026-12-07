"use client";
import { useMutation } from "@tanstack/react-query";
import { CheckCircle2, CircleDashed, Clock, Mic } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { Badge, Button, ErrorBox, StatusBadge } from "@/components/ui";
import { post } from "@/lib/api";
import type { InterviewRequirementOut } from "@/lib/types";

const STATUS_TEXT: Record<string, string> = {
  satisfied: "Passed", pending: "To do", in_progress: "In progress", awaiting_review: "Submitted: awaiting review",
  failed: "Not passed", expired: "Qualification expired", attempts_used: "No attempts left",
};

/** One required interview (a snapshot of the exact version required) with the right action. */
export function InterviewRequirementRow({ req, canStart = true }: { req: InterviewRequirementOut; canStart?: boolean }) {
  const router = useRouter();
  const start = useMutation({
    mutationFn: () => post<{ id: string }>(`/me/interview-catalogue/${req.version_id}/start`),
    onSuccess: (s) => router.push(`/expert/interviews/${s.id}`),
  });
  const open = req.session && ["invited", "in_progress"].includes(req.session.status);
  return (
    <div className="rounded-xl border border-border bg-surface p-4" data-testid="interview-requirement">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div className="flex gap-3">
          {req.status === "satisfied" ? <CheckCircle2 className="mt-0.5 size-5 shrink-0 text-success" aria-hidden /> : <CircleDashed className="mt-0.5 size-5 shrink-0 text-muted" aria-hidden />}
          <div>
            <p className="font-medium">Interview: {req.name} <span className="font-normal text-muted">v{req.version}</span></p>
            <p className="mt-0.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-sm text-muted">
              {req.duration_minutes && <span className="inline-flex items-center gap-1"><Clock className="size-3.5" aria-hidden />{req.duration_minutes} min</span>}
              <span className="inline-flex items-center gap-1"><Mic className="size-3.5" aria-hidden />{req.answer_formats.join(" or ")} answers</span>
              <span>{req.attempts_used} of {req.max_attempts} attempts used</span>
            </p>
            <div className="mt-2 flex flex-wrap gap-1.5">
              {req.carried_over && <Badge tone="success">Reused qualification</Badge>}
              {req.added_by_transition && <Badge tone="info">Added when the interview was updated</Badge>}
              {req.passed_older_version && req.status !== "satisfied" && <Badge tone="warning">You passed an older version; this version is new</Badge>}
            </div>
          </div>
        </div>
        <div className="flex items-center gap-2">
          {req.status === "satisfied" ? <StatusBadge status="passed" /> : <Badge tone={req.status === "pending" ? "neutral" : "info"}>{STATUS_TEXT[req.status] ?? req.status}</Badge>}
          {open ? <Link className="text-sm font-medium text-primary hover:underline" href={`/expert/interviews/${req.session!.id}`}>{req.session!.status === "invited" ? "Open" : "Continue"}</Link>
            : canStart && ["pending", "expired"].includes(req.status) && req.attempts_used < req.max_attempts && (
              <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>Start interview</Button>
            )}
        </div>
      </div>
      <ErrorBox error={start.error} />
      {req.status === "satisfied" && <p className="mt-2 text-xs text-muted">A pass is a reusable qualification reviewed by a person. It doesn&apos;t guarantee work.</p>}
    </div>
  );
}
