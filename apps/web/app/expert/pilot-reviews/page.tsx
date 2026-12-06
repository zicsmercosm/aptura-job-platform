"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Card, Empty, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api } from "@/lib/api";

type P = { id: string; assessment: string; version: number; status: string; version_status: string };

export default function PilotReviews() {
  const q = useQuery({ queryKey: ["pilots"], queryFn: () => api<P[]>("/me/pilot-reviews") });
  return (
    <>
      <PageHeader title="Pilot reviews" subtitle="Draft assessments ops asked you to check before they go live. You won't take these versions yourself." />
      {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : !q.data?.length ? <Empty title="No pilot invitations" /> : (
        <div className="space-y-3">{q.data.map((p) => (
          <Link key={p.id} href={`/expert/pilot-reviews/${p.id}`}><Card className="flex items-center justify-between hover:border-primary"><span className="font-medium">{p.assessment} v{p.version}</span><StatusBadge status={p.status} /></Card></Link>
        ))}</div>
      )}
    </>
  );
}
