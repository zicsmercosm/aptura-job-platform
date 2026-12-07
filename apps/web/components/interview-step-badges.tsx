"use client";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { ReasonModal } from "@/components/reason-modal";
import { Badge } from "@/components/ui";
import { post } from "@/lib/api";
import type { InterviewRequirementOut } from "@/lib/types";

/** Ops view of an application's or membership's interview steps. A step that an interview transition added can be
 * withdrawn (audited, with a reason), for example after the job or project went back to its former version. */
export function InterviewStepBadges({ steps, canWithdraw = true, onChanged }: {
  steps?: InterviewRequirementOut[]; canWithdraw?: boolean; onChanged: () => void;
}) {
  const [target, setTarget] = useState<InterviewRequirementOut | null>(null);
  const withdraw = useMutation({
    mutationFn: (b: { id: string; reason: string }) => post(`/ops/interview-requirements/${b.id}/withdraw`, { reason: b.reason }),
    onSuccess: () => { toast.success("Interview step withdrawn. The record is kept in the history."); setTarget(null); onChanged(); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (!steps?.length) return null;
  return (
    <>
      {steps.map((i) => (
        <span key={i.requirement_id} className="inline-flex items-center gap-1">
          <Badge tone={i.status === "satisfied" ? "success" : i.status === "failed" ? "danger" : "info"}>
            {i.name} v{i.version} {i.status === "satisfied" ? "✓" : i.status.replace("_", " ")}
          </Badge>
          {canWithdraw && i.added_by_transition && i.status !== "satisfied" && (
            <button type="button" className="text-xs text-primary hover:underline" data-testid="withdraw-interview-step"
              onClick={(ev) => { ev.stopPropagation(); setTarget(i); }}>Withdraw</button>
          )}
        </span>
      ))}
      <ReasonModal open={target !== null} title={target ? `Withdraw '${target.name}' (v${target.version})?` : ""} confirm="Withdraw step"
        loading={withdraw.isPending} onClose={() => setTarget(null)}
        onConfirm={(reason) => target && withdraw.mutate({ id: target.requirement_id, reason })}>
        <p className="text-sm text-muted">This step was added when the interview was updated. Withdrawing it means it no longer
          gates this record. The expert is notified and their interview history is unchanged.</p>
      </ReasonModal>
    </>
  );
}
