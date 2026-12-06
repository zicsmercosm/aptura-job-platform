"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import { Button, Card, Empty, ErrorBox, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Item = { id: string; kind_label: string; summary: string; status: string; expert_response: string | null; decision_reason: string | null; created_at: string; subject_type: string };

function ItemCard({ s }: { s: Item }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const respond = useMutation({ mutationFn: () => post(`/me/integrity/${s.id}/respond`, { response: text }), onSuccess: () => qc.invalidateQueries({ queryKey: ["my-integrity"] }) });
  return (
    <Card className="space-y-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div><p className="font-medium">{s.kind_label}</p><p className="text-xs text-muted">Your {s.subject_type === "attempt" ? "assessment" : "proposal"} · {dateTime(s.created_at)}</p></div>
        <StatusBadge status={s.status} />
      </div>
      <p className="whitespace-pre-wrap text-sm">{s.summary}</p>
      {s.expert_response && <p className="rounded-lg bg-surface-2 p-3 text-sm"><span className="font-medium">Your response: </span>{s.expert_response}</p>}
      {s.decision_reason && <p className="text-sm"><span className="font-medium">Reviewer&apos;s decision: </span>{s.decision_reason}</p>}
      {s.status === "shared" && (
        <div className="space-y-2">
          <Textarea rows={4} aria-label="Your response" placeholder="Explain in your own words. You can also say if you think the finding is wrong." value={text} onChange={(e) => setText(e.target.value)} />
          <ErrorBox error={respond.error} />
          <Button size="sm" disabled={text.trim().length < 10} loading={respond.isPending} onClick={() => respond.mutate()}>Send response</Button>
        </div>
      )}
    </Card>
  );
}

export default function MyIntegrity() {
  const q = useQuery({ queryKey: ["my-integrity"], queryFn: () => api<Item[]>("/me/integrity") });
  if (q.isLoading) return <Spinner />;
  return (
    <>
      <PageHeader title="Reviews of my work" subtitle="When a reviewer has a question about a submission, it appears here. Nothing is decided automatically: you can respond or challenge the finding, and a person makes any decision." />
      <ErrorBox error={q.error} />
      {(q.data ?? []).length === 0 ? <Empty title="Nothing to respond to" /> : <div className="space-y-3">{q.data!.map((s) => <ItemCard key={s.id} s={s} />)}</div>}
    </>
  );
}
