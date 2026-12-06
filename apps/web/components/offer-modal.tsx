"use client";
import { useMutation } from "@tanstack/react-query";
import { useState } from "react";
import { toast } from "sonner";
import { Button, Field, Input, Modal, Textarea } from "@/components/ui";
import { post } from "@/lib/api";
import type { Job } from "@/lib/types";

export function OfferModal({ open, onClose, expertId, applicationId, job, onSent }: { open: boolean; onClose: () => void; expertId: string; applicationId?: string; job?: Job; onSent: () => void }) {
  const [rate, setRate] = useState(job?.pay_max ?? job?.pay_min ?? "");
  const [terms, setTerms] = useState(job ? `Paid ${job.pay_unit === "hour" ? "hourly" : `per ${job.pay_unit}`} for approved work. Engagement is project-based with no minimum hours.` : "");
  const send = useMutation({
    mutationFn: () => post("/ops/offers", { expert_id: expertId, application_id: applicationId, rate: rate || null, currency: job?.currency ?? "USD", terms }),
    onSuccess: () => { toast.success("Offer sent"); onSent(); onClose(); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Modal open={open} onClose={onClose} title="Send offer">
      <div className="space-y-4">
        <Field label={`Rate (${job?.currency ?? "USD"} per ${job?.pay_unit ?? "hour"})`} htmlFor="rate"><Input id="rate" type="number" min={0} step="0.01" value={rate} onChange={(e) => setRate(e.target.value)} /></Field>
        <Field label="Terms" htmlFor="terms"><Textarea id="terms" rows={4} value={terms} onChange={(e) => setTerms(e.target.value)} /></Field>
        <p className="text-xs text-muted">Expires in 14 days. After acceptance the expert verifies their identity and signs the current MSA.</p>
        <div className="flex justify-end gap-2"><Button variant="secondary" onClick={onClose}>Cancel</Button><Button loading={send.isPending} onClick={() => send.mutate()} data-testid="confirm-offer">Send offer</Button></div>
      </div>
    </Modal>
  );
}
