"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import type { DetectorStatus, Signal } from "@/components/integrity-panel";
import { Badge, Card, Empty, ErrorBox, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime } from "@/lib/format";

export default function IntegrityQueue() {
  const [status, setStatus] = useState("open");
  const q = useQuery({ queryKey: ["integrity-queue", status], queryFn: () => api<{ detector: DetectorStatus; signals: Signal[] }>(`/ops/integrity${status ? `?status=${status}` : ""}`) });
  return (
    <>
      <PageHeader title="Integrity review" subtitle="Review signals on submissions. Each is a prompt for a person, never an automatic penalty."
        actions={<Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          {[["open", "Open"], ["shared", "Shared"], ["responded", "Responded"], ["confirmed_violation", "Confirmed"], ["dismissed", "Dismissed"], ["", "All"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>} />
      {q.data && <p className="mb-3 text-sm text-muted">AI-content detector: {q.data.detector.note}.</p>}
      {q.isLoading ? <Spinner /> : <ErrorBox error={q.error} />}
      {q.data && (q.data.signals.length === 0 ? <Empty title="Nothing here" /> : (
        <div className="space-y-2">
          {q.data.signals.map((s) => (
            <Card key={s.id} className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <Link className="font-medium hover:text-primary hover:underline" href={s.subject_type === "proposal" ? `/ops/proposals/${s.subject_id}` : `/ops/reviews/${s.subject_id}`}>{s.kind_label}</Link>
                <p className="text-sm text-muted">{s.subject_type === "proposal" ? "Proposal" : "Assessment attempt"} · {dateTime(s.created_at)} · {s.summary.slice(0, 120)}</p>
              </div>
              <div className="flex items-center gap-2">{s.details?.simulated === true && <Badge tone="warning">Simulated</Badge>}<StatusBadge status={s.status} /></div>
            </Card>
          ))}
        </div>
      ))}
    </>
  );
}
