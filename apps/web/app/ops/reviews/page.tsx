"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Empty, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";
import { dateTime } from "@/lib/format";

type ReviewRow = {
  id: string; expert_id: string; expert_name: string; assessment: string; version: number; attempt_no: number; max_attempts: number;
  status: string; auto_score: number | null; final_score: number | null; passing_score: number; grading_source: string | null;
  submitted_at: string | null;
};

export default function Reviews() {
  const { data, isLoading } = useQuery({ queryKey: ["reviews"], queryFn: () => api<ReviewRow[]>("/ops/reviews"), refetchInterval: 4000 });
  return (
    <>
      <PageHeader title="Assessment reviews" subtitle="Submitted attempts that need a person: written answers to grade, or results set to manual decision." />
      {isLoading ? <Spinner /> : !data?.length ? <Empty title="Review queue is empty">New submissions appear here automatically.</Empty> : (
        <div className="overflow-x-auto rounded-xl border border-border bg-surface">
          <table className="w-full text-sm">
            <thead className="bg-surface-2 text-left text-xs uppercase text-muted"><tr>{["Expert", "Assessment", "Attempt", "Score", "Graded by", "Submitted", "Status"].map((h) => <th key={h} className="px-4 py-2">{h}</th>)}</tr></thead>
            <tbody>
              {data.map((r) => (
                <tr key={r.id} className="border-t border-border hover:bg-surface-2/50">
                  <td className="px-4 py-3"><Link className="font-medium hover:text-primary" href={`/ops/reviews/${r.id}`}>{r.expert_name}</Link></td>
                  <td className="px-4 py-3">{r.assessment} <span className="text-muted">v{r.version}</span></td>
                  <td className="px-4 py-3 text-muted">{r.attempt_no} of {r.max_attempts}</td>
                  <td className="px-4 py-3">{r.auto_score != null ? <span className={r.auto_score >= r.passing_score ? "text-success" : "text-danger"}>{r.auto_score}%</span> : <span className="text-muted">–</span>} <span className="text-xs text-muted">/ {r.passing_score}%</span></td>
                  <td className="px-4 py-3 text-muted">{r.grading_source ?? "Pending"}</td>
                  <td className="px-4 py-3 text-muted">{dateTime(r.submitted_at)}</td>
                  <td className="px-4 py-3"><StatusBadge status={r.status} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}
