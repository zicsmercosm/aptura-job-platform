"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { toast } from "sonner";
import { Button, Card, Empty, ErrorBox, Field, PageHeader, Select, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type Req = { id: string; category: string; message: string; status: string; resolution: string | null; created_at: string; resolved_at: string | null };
const CATEGORIES = [
  ["assessment_adjustment", "Assessment adjustment or accessibility"],
  ["payment", "Payment question"],
  ["project", "Project question"],
  ["technical", "Technical problem"],
  ["data_request", "My data (copy, correction or deletion)"],
  ["other", "Something else"],
] as const;

function SupportInner() {
  const params = useSearchParams();
  const qc = useQueryClient();
  const initial = params.get("category");
  const [category, setCategory] = useState<string>(CATEGORIES.some(([c]) => c === initial) ? initial! : "other");
  const [message, setMessage] = useState("");
  const context: Record<string, string> = {};
  for (const k of ["assessment_requirement_id", "project_id", "attempt_id"]) { const v = params.get(k); if (v) context[k === "assessment_requirement_id" ? "requirement_id" : k] = v; }
  const list = useQuery({ queryKey: ["support"], queryFn: () => api<Req[]>("/me/support-requests") });
  const create = useMutation({
    mutationFn: () => post<Req>("/me/support-requests", { category, message, context }),
    onSuccess: () => { setMessage(""); qc.invalidateQueries({ queryKey: ["support"] }); toast.success("Sent to the ops team"); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <>
      <PageHeader title="Support" subtitle="A person on the ops team answers every request." />
      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1fr)]">
        <Card className="space-y-4">
          <Field label="Topic" htmlFor="cat">
            <Select id="cat" value={category} onChange={(e) => setCategory(e.target.value)}>
              {CATEGORIES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
            </Select>
          </Field>
          <Field label="Message" htmlFor="msg" hint={category === "assessment_adjustment" ? "Describe the adjustment you need (for example extra time). You don't need to share medical details." : undefined}>
            <Textarea id="msg" rows={5} value={message} onChange={(e) => setMessage(e.target.value)} />
          </Field>
          <Button loading={create.isPending} disabled={message.trim().length < 5} onClick={() => create.mutate()} data-testid="support-send">Send</Button>
        </Card>
        <div className="space-y-3">
          {list.isLoading ? <Spinner /> : list.error ? <ErrorBox error={list.error} /> : !list.data?.length ? <Empty title="No requests yet" /> :
            list.data.map((r) => (
              <Card key={r.id}>
                <div className="flex items-center justify-between gap-2"><span className="font-medium">{CATEGORIES.find(([c]) => c === r.category)?.[1] ?? r.category}</span><StatusBadge status={r.status} /></div>
                <p className="mt-1 whitespace-pre-wrap text-sm">{r.message}</p>
                <p className="mt-1 text-xs text-muted">{dateTime(r.created_at)}</p>
                {r.resolution && <p className="mt-2 rounded-md bg-surface-2 p-2 text-sm"><span className="font-medium">Reply:</span> {r.resolution}</p>}
              </Card>
            ))}
        </div>
      </div>
    </>
  );
}

export default function SupportPage() {
  return <Suspense fallback={<Spinner />}><SupportInner /></Suspense>;
}
