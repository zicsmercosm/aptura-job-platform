"use client";
import { useState } from "react";
import { Button, Field, Modal, Textarea } from "@/components/ui";

/** Asks for a reason before a consequential action (reject, remove, override). */
export function ReasonModal({ open, title, label = "Reason", confirm, tone = "danger", required = true, onClose, onConfirm, loading, children }: {
  open: boolean; title: string; label?: string; confirm: string; tone?: "danger" | "primary"; required?: boolean;
  onClose: () => void; onConfirm: (reason: string) => void; loading?: boolean; children?: React.ReactNode;
}) {
  const [reason, setReason] = useState("");
  return (
    <Modal open={open} onClose={onClose} title={title}>
      <div className="space-y-4">
        {children}
        <Field label={label} htmlFor="reason"><Textarea id="reason" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="This is recorded in the expert's history." /></Field>
        <div className="flex justify-end gap-2">
          <Button variant="secondary" onClick={onClose}>Cancel</Button>
          <Button variant={tone === "danger" ? "danger" : "primary"} loading={loading} disabled={required && !reason.trim()} onClick={() => onConfirm(reason.trim())}>{confirm}</Button>
        </div>
      </div>
    </Modal>
  );
}
