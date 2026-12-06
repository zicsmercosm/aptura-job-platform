"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { toast } from "sonner";
import { Sparkles, Send } from "lucide-react";
import { Badge, Button, Card, LoadError, SectionHeader } from "@/components/ui";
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
  if (q.isError) return <LoadError what="your invitations" onRetry={() => q.refetch()} />;
  if (!q.data?.length) return null;
  return (
    <Card className="space-y-2" data-testid="job-invitations">
      <SectionHeader icon={Send} title="Invitations to apply" description="Ops invited you to these jobs. Applying is still your choice." />
      {q.data.map((i) => (
        <div key={i.id} className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-border bg-surface-2/50 p-3 text-sm">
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
    <Card className="space-y-3" data-testid="recommendations">
      <SectionHeader icon={Sparkles} title="Recommended for you" description="Open work that matches skills on your profile." />
      <ul className="divide-y divide-border text-sm">
        {q.data.slice(0, 5).map((r) => (
          <li key={r.job_id} className="py-2.5 first:pt-0 last:pb-0"><Link className="font-medium text-foreground hover:text-primary hover:underline" href={`/expert/jobs/${r.job_id}`}>{r.title}</Link>
            {r.visibility === "internal" && <Badge className="ml-2" tone="info">Internal</Badge>}
            <p className="mt-0.5 text-xs text-muted">{r.reason}</p></li>
        ))}
      </ul>
    </Card>
  );
}
