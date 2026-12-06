"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { Badge, Empty, LinkButton, PageHeader, Select, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { date, money } from "@/lib/format";
import type { Job } from "@/lib/types";

export default function OpsJobs() {
  const [status, setStatus] = useState("");
  const { data, isLoading } = useQuery({ queryKey: ["ops-jobs", status], queryFn: () => api<Job[]>(`/ops/jobs${status ? `?status=${status}` : ""}`), refetchInterval: 5000 });
  return (
    <>
      <PageHeader title="Jobs" actions={<LinkButton href="/ops/jobs/new">New job</LinkButton>} />
      <div className="mb-4 w-48"><Select aria-label="Filter by status" value={status} onChange={(e) => setStatus(e.target.value)}><option value="">All statuses</option><option value="draft">Draft</option><option value="published">Published</option><option value="closed">Closed</option></Select></div>
      {isLoading ? <Spinner /> : !data?.length ? <Empty title="No jobs yet" action={<LinkButton href="/ops/jobs/new">Create a job</LinkButton>} /> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-surface-2 text-left text-xs uppercase text-muted"><tr>{["Job", "Type", "Pay", "Steps", "Applicants", "Published", "Status"].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}</tr></thead>
            <tbody>
              {data.map((j) => (
                <tr key={j.id} className="border-t border-border hover:bg-surface-2/50">
                  <td className="px-4 py-3"><Link className="font-medium hover:text-primary" href={`/ops/jobs/${j.id}`}>{j.title}</Link>{j.project_name && <p className="text-xs text-muted">{j.project_name}</p>}</td>
                  <td className="px-4 py-3"><Badge tone={j.job_type === "evergreen" ? "info" : "success"}>{j.job_type === "evergreen" ? "Evergreen" : "Project"}</Badge></td>
                  <td className="px-4 py-3 text-muted">{money(j.pay_min, j.pay_max, j.currency, j.pay_unit)}</td>
                  <td className="px-4 py-3 text-muted">{j.steps.length}</td>
                  <td className="px-4 py-3 font-medium">{j.applicant_count}</td>
                  <td className="px-4 py-3 text-muted">{date(j.published_at)}</td>
                  <td className="px-4 py-3"><StatusBadge status={j.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
