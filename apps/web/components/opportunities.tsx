"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { toast } from "sonner";
import { Badge, Button, Card } from "@/components/ui";
import { api, post } from "@/lib/api";

type Invitation = { id: string; job_id: string; job_title: string; message: string; status: string; visibility: string };
type Rec = { job_id: string; title: string; summary: string; visibility: string; invited: boolean; matched_skills: string[]; reason: string };

export function Invitations() {
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["job-invitations-me"], queryFn: () => api<Invitation[]>("/me/job-invitations") });
  const decline = useMutation({
    mutationFn: (id: string) => post(`/me/job-invitations/${id}/decline`),
    onSuccess: () => { qc.invalidateQueries({ queryKey: ["job-invitations-me"] }); qc.invalidateQueries({ queryKey: ["recommendations"] }); toast.success("Invitation declined"); },
    onError: (e) => toast.error((e as Error).message),
  });
  if (q.isError) return <Card className="text-sm text-danger">Couldn&apos;t load your invitations. <button className="underline" onClick={() => q.refetch()}>Try again</button></Card>;
  if (!q.data?.length) return null;
  return (
    <Card className="space-y-2" data-testid="job-invitations">
      <p className="font-semibold">Invitations to apply</p>
      {q.data.map((i) => (
        <div key={i.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border p-3 text-sm">
          <div><Link className="font-medium text-primary hover:underline" href={`/expert/jobs/${i.job_id}`}>{i.job_title}</Link>
            {i.visibility === "invite_only" && <Badge className="ml-2" tone="warning">By invitation</Badge>}
            {i.message && <p className="text-muted">{i.message}</p>}</div>
          <Button size="sm" variant="ghost" onClick={() => decline.mutate(i.id)}>Not interested</Button>
        </div>
      ))}
    </Card>
  );
}

export function Recommendations() {
  const q = useQuery({ queryKey: ["recommendations"], queryFn: () => api<Rec[]>("/me/recommendations") });
  if (!q.data?.length) return null;
  return (
    <Card className="space-y-2" data-testid="recommendations">
      <p className="font-semibold">Recommended for you</p>
      <ul className="space-y-2 text-sm">
        {q.data.slice(0, 5).map((r) => (
          <li key={r.job_id}><Link className="font-medium text-primary hover:underline" href={`/expert/jobs/${r.job_id}`}>{r.title}</Link>
            {r.visibility === "internal" && <Badge className="ml-2" tone="info">Internal</Badge>}
            <p className="text-xs text-muted">{r.reason}</p></li>
        ))}
      </ul>
    </Card>
  );
}
