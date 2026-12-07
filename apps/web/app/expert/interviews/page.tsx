"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { Award, Clock, Mic } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { StaggerGroup, StaggerItem } from "@/components/motion";
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, PageSkeleton, SectionHeader, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { date } from "@/lib/format";

type S = { id: string; name: string; status: string; due_at: string | null };
type Item = {
  definition_id: string; version_id: string; name: string; description: string; domain: string | null; competencies: string[];
  visibility: "catalogue" | "invitation"; version: number; question_count: number; duration_minutes: number | null; answer_formats: string[];
  max_attempts: number; attempts_used: number; adaptive: boolean; can_start: boolean; blocked_reason: string | null; open_session_id: string | null;
  passed_until: string | null; older_version_passed: boolean; required_by: { type: string; id: string; name: string; link: string }[];
};
type Catalogue = { items: Item[]; completed: { session_id: string; name: string; version: number | null; outcome: string; decided_at: string | null; valid_until: string | null; current: boolean }[]; note: string };

function CatalogueCard({ it }: { it: Item }) {
  const router = useRouter();
  const start = useMutation({ mutationFn: () => post<{ id: string }>(`/me/interview-catalogue/${it.version_id}/start`), onSuccess: (s) => router.push(`/expert/interviews/${s.id}`) });
  return (
    <Card className="flex h-full flex-col gap-3" data-testid="catalogue-item">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div><p className="font-semibold">{it.name} <span className="font-normal text-muted">v{it.version}</span></p>{it.domain && <p className="text-sm text-muted">{it.domain}</p>}</div>
        {it.passed_until ? <Badge tone="success">Passed · valid to {date(it.passed_until)}</Badge> : it.visibility === "invitation" ? <Badge>Required for you</Badge> : null}
      </div>
      {it.description && <p className="text-sm">{it.description}</p>}
      <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted">
        <span>{it.question_count} questions</span>
        {it.duration_minutes && <span className="inline-flex items-center gap-1"><Clock className="size-3.5" aria-hidden />{it.duration_minutes} min</span>}
        <span className="inline-flex items-center gap-1"><Mic className="size-3.5" aria-hidden />{it.answer_formats.join(" or ")}</span>
        <span>{it.attempts_used} of {it.max_attempts} attempts used</span>
      </p>
      {it.required_by.length > 0 && <p className="text-sm">Required by: {it.required_by.map((r, i) => <span key={`${r.type}-${r.id}`}>{i > 0 && ", "}<Link className="text-primary hover:underline" href={r.link}>{r.name}</Link></span>)}</p>}
      {it.older_version_passed && !it.passed_until && <p className="text-xs text-warning">You passed an earlier version. This version is new, so it needs a new attempt where it&apos;s required.</p>}
      <div className="mt-auto">
        <ErrorBox error={start.error} />
        {it.open_session_id ? <Button size="sm" onClick={() => router.push(`/expert/interviews/${it.open_session_id}`)}>Continue</Button>
          : it.passed_until ? null
          : it.can_start ? <Button size="sm" loading={start.isPending} onClick={() => start.mutate()}>Start interview</Button>
          : <p className="text-xs text-muted">{it.blocked_reason}</p>}
      </div>
    </Card>
  );
}

export default function MyInterviews() {
  const q = useQuery({ queryKey: ["my-interviews"], queryFn: () => api<S[]>("/me/interviews") });
  const cat = useQuery({ queryKey: ["interview-catalogue"], queryFn: () => api<Catalogue>("/me/interview-catalogue") });
  if (q.isLoading || cat.isLoading) return <PageSkeleton label="Loading interviews" rows={3} />;
  const active = (q.data ?? []).filter((s) => ["invited", "in_progress", "submitted", "evaluated"].includes(s.status));
  return (
    <>
      <PageHeader title="Interviews" subtitle="Written or recorded interviews, reviewed by a person. A pass is a reusable qualification; it doesn't guarantee work." />
      <ErrorBox error={q.error || cat.error} />
      <section className="mb-8 space-y-3">
        <SectionHeader title="Your interviews" />
        {!active.length ? <p className="text-sm text-muted">Nothing in progress.</p> : active.map((s) => (
          <Link key={s.id} href={`/expert/interviews/${s.id}`} className="block"><Card className="flex items-center justify-between hover:border-primary">
            <span className="font-medium">{s.name}</span><span className="flex items-center gap-2 text-sm text-muted">{s.status === "invited" && s.due_at && `start by ${new Date(s.due_at).toLocaleDateString()}`}<StatusBadge status={s.status} /></span>
          </Card></Link>
        ))}
      </section>
      <section className="mb-8 space-y-3">
        <SectionHeader title="Available interviews" description="Start one without waiting for an invitation where it's open to you or required by your jobs and projects." />
        {!cat.data?.items.length ? <Empty title="No interviews available right now" /> : (
          <StaggerGroup className="grid gap-3 lg:grid-cols-2">{cat.data.items.map((it) => <StaggerItem key={it.version_id}><CatalogueCard it={it} /></StaggerItem>)}</StaggerGroup>
        )}
      </section>
      {!!cat.data?.completed.length && (
        <section className="space-y-3">
          <SectionHeader title="Completed" icon={Award} />
          <ul className="divide-y divide-border rounded-xl border border-border bg-surface text-sm">
            {cat.data.completed.map((c) => (
              <li key={c.session_id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                <Link className="hover:text-primary" href={`/expert/interviews/${c.session_id}`}>{c.name}{c.version ? ` v${c.version}` : ""} <span className="text-muted">· decided {date(c.decided_at)}</span></Link>
                <span className="flex items-center gap-2"><StatusBadge status={c.outcome} />{c.outcome === "passed" && (c.current ? <Badge tone="success">Valid to {date(c.valid_until)}</Badge> : <Badge>Expired</Badge>)}</span>
              </li>
            ))}
          </ul>
          <p className="text-xs text-muted">{cat.data.note}</p>
        </section>
      )}
    </>
  );
}
