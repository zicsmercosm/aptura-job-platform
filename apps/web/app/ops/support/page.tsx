"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Req = { id: string; category: string; message: string; status: string; resolution: string | null; created_at: string; expert_id: string; expert_name: string; context: Record<string, string> };

function Row({ r }: { r: Req }) {
  const qc = useQueryClient();
  const [text, setText] = useState("");
  const resolve = useMutation({
    mutationFn: () => post(`/ops/support-requests/${r.id}/resolve`, { resolution: text }),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["ops-support"] }); toast.success("Resolved"); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card>
      <div className="flex flex-wrap items-center gap-2">
        <Link className="font-medium text-primary hover:underline" href={`/ops/experts/${r.expert_id}`}>{r.expert_name}</Link>
        <Badge>{r.category.replaceAll("_", " ")}</Badge><StatusBadge status={r.status} />
        <span className="ml-auto text-xs text-muted">{dateTime(r.created_at)}</span>
      </div>
      <p className="mt-2 whitespace-pre-wrap text-sm">{r.message}</p>
      {Object.keys(r.context ?? {}).length > 0 && <p className="mt-1 text-xs text-muted">Context: {Object.entries(r.context).map(([k, v]) => `${k}=${v}`).join(", ")}</p>}
      {r.status === "open" ? (
        <div className="mt-3 flex gap-2">
          <Textarea rows={2} placeholder="Reply and resolution (shown to the expert)" value={text} onChange={(e) => setText(e.target.value)} />
          <Button loading={resolve.isPending} disabled={text.trim().length < 2} onClick={() => resolve.mutate()}>Resolve</Button>
        </div>
      ) : r.resolution && <p className="mt-2 rounded-md bg-surface-2 p-2 text-sm">{r.resolution}</p>}
    </Card>
  );
}

export default function OpsSupport() {
  const [status, setStatus] = useState("open");
  const q = useQuery({ queryKey: ["ops-support", status], queryFn: () => api<Req[]>(`/ops/support-requests?status=${status}`) });
  return (
    <>
      <PageHeader title="Support requests" subtitle="Adjustments, payment, project and data requests from experts, and assistant hand-offs."
        actions={<Select value={status} onChange={(e) => setStatus(e.target.value)}><option value="open">Open</option><option value="resolved">Resolved</option></Select>} />
      <div className="space-y-3">
        {q.isLoading ? <Spinner /> : q.error ? <ErrorBox error={q.error} /> : !q.data?.length ? <Empty title="Nothing here" /> : q.data.map((r) => <Row key={r.id} r={r} />)}
      </div>
    </>
  );
}
