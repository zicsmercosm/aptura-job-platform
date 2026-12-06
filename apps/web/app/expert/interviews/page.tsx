"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, Empty, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

type S = { id: string; name: string; status: string; due_at: string | null };

export default function MyInterviews() {
  const q = useQuery({ queryKey: ["my-interviews"], queryFn: () => api<S[]>("/me/interviews") });
  return (
    <>
      <PageHeader title="Interviews" subtitle="Asynchronous interviews: answer in writing or by recording, at your own pace before the deadline." />
      {q.isLoading ? <Spinner /> : !q.data?.length ? <Empty title="No interviews" /> : (
        <div className="space-y-3">{q.data.map((s) => (
          <Link key={s.id} href={`/expert/interviews/${s.id}`}><Card className="flex items-center justify-between hover:border-primary">
            <span className="font-medium">{s.name}</span><span className="flex items-center gap-2 text-sm text-muted">{s.due_at && `due ${new Date(s.due_at).toLocaleDateString()}`}<StatusBadge status={s.status} /></span>
          </Card></Link>
        ))}</div>
      )}
    </>
  );
}
