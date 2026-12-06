"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Card, Empty, ErrorBox, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime } from "@/lib/format";
import type { Proposal } from "@/lib/proposals";

export default function OpsProposals() {
  const [status, setStatus] = useState("submitted");
  const q = useQuery({ queryKey: ["ops-proposals", status], queryFn: () => api<Proposal[]>(`/ops/proposals${status ? `?status=${status}` : ""}`) });
  return (
    <>
      <PageHeader title="Project proposals" subtitle="Proposals are separate from qualification and task work. Accepting one records the decision only; it never passes an assessment or assigns the expert. Proposal forms are built on each project's page."
        actions={<Select aria-label="Status" value={status} onChange={(e) => setStatus(e.target.value)}>
          {[["submitted", "Submitted"], ["accepted", "Accepted"], ["rejected", "Rejected"], ["withdrawn", "Withdrawn"], ["", "All"]].map(([v, l]) => <option key={v} value={v}>{l}</option>)}
        </Select>} />
      {q.isLoading ? <Spinner /> : <ErrorBox error={q.error} />}
      {q.data && (q.data.length === 0 ? <Empty title="No proposals" /> : (
        <div className="space-y-2">
          {q.data.map((p) => (
            <Card key={p.id} className="flex flex-wrap items-center justify-between gap-3">
              <div>
                <Link className="font-medium hover:text-primary hover:underline" href={`/ops/proposals/${p.id}`}>{p.expert_name} · {p.title}</Link>
                <p className="text-sm text-muted">{p.project_name} · {p.role}{p.category ? ` · ${p.category}` : ""} · submitted {dateTime(p.submitted_at)}</p>
              </div>
              <StatusBadge status={p.status} />
            </Card>
          ))}
        </div>
      ))}
    </>
  );
}
