"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowRight, Check, Copy, Link2, Sparkles } from "lucide-react";
import Link from "next/link";
import { use } from "react";
import { toast } from "sonner";
import { InterviewRequirementRow } from "@/components/interview-requirement";
import { ExpandableJobDescription } from "@/components/job-description";
import { FadeIn, motion, transitions } from "@/components/motion";
import { StepRow } from "@/components/step-runner";
import { Badge, Button, Callout, Card, ErrorBox, LinkButton, PageHeader, PageSkeleton, SectionHeader, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { cn } from "@/lib/cn";
import { date, dateTime, money } from "@/lib/format";
import type { Application, InterviewRequirementOut, Job } from "@/lib/types";

type Rate = { rate: string | null; currency: string; unit: string; status: string; label: string; version?: number; weekly_hours?: number | null };
type Workspace = {
  application: { id: string; status: string; submitted_at: string; decided_at: string | null; decision_reason: string | null;
    progress: { stages: string[]; current: number | null; closed: boolean }; timeline: { at: string; label: string; state: string | null }[] };
  job: Job; evergreen_note: string | null; interviews: InterviewRequirementOut[];
  reused_qualifications: { kind: string; name: string }[];
  compensation: { advertised: { min: string | null; max: string | null; unit: string; currency: string; label: string };
    offer: Rate | null; project_terms: Rate | null; note: string };
  onboarding: { ready: boolean; outstanding: { code: string; message: string }[]; platform_note: string };
  project: { id: string; name: string; membership_status: string | null; hub_link: string | null } | null;
  next_action: { label: string; link: string | null };
  links: { job: string };
  referral: { available: boolean; create: string; rule: string } | null;
};

function Progress({ p }: { p: Workspace["application"]["progress"] }) {
  return (
    <ol className="flex items-center gap-2" aria-label="Application progress">
      {p.stages.map((s, i) => {
        const done = p.current !== null && i < p.current || (p.current === p.stages.length - 1 && i === p.current);
        const now = p.current === i && !done;
        return (
          <li key={s} className="flex flex-1 items-center gap-2">
            <span className={cn("grid size-6 shrink-0 place-items-center rounded-full border text-xs font-semibold",
              done ? "border-success bg-success text-white" : now ? "border-primary bg-primary-soft text-primary" : "border-border text-muted",
              p.closed && "opacity-50")} aria-current={now ? "step" : undefined}>
              {done ? <Check className="size-3.5" aria-hidden /> : i + 1}
            </span>
            <span className={cn("text-xs font-medium sm:text-sm", now ? "text-foreground" : "text-muted")}>{s}</span>
            {i < p.stages.length - 1 && (
              <span className="relative h-0.5 flex-1 overflow-hidden rounded bg-border">
                <motion.span className="absolute inset-y-0 left-0 bg-success" initial={false} animate={{ width: done ? "100%" : "0%" }} transition={transitions.slow} />
              </span>
            )}
          </li>
        );
      })}
    </ol>
  );
}

function rateText(r: Rate) {
  return r.rate ? `${money(r.rate, null, r.currency, r.unit)}${r.weekly_hours ? ` · ${r.weekly_hours} h/week` : ""}` : "Rate not set";
}

export default function ApplicationPage({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const { data: app, error: appError, refetch: refetchApp } = useQuery({ queryKey: ["application", id], queryFn: () => api<Application>(`/me/applications/${id}`), refetchInterval: 8000 });
  const { data: w, isLoading, error } = useQuery({ queryKey: ["application-workspace", id], queryFn: () => api<Workspace>(`/me/applications/${id}/workspace`), refetchInterval: 8000 });
  const withdraw = useMutation({ mutationFn: () => post(`/me/applications/${id}/withdraw`), onSuccess: () => qc.invalidateQueries() });
  const refer = useMutation({
    mutationFn: () => post<{ path: string }>(w!.referral!.create.replace(/^\/api\/v1/, "")),
    onSuccess: async (r) => {
      const url = `${window.location.origin}${r.path}`;
      try { await navigator.clipboard.writeText(url); toast.success("Referral link copied", { description: url }); }
      catch { toast.success("Your referral link", { description: url }); }
    },
    onError: (e) => toast.error((e as Error).message),
  });
  if (isLoading) return <PageSkeleton label="Loading application" rows={3} />;
  if (!w) return <ErrorBox error={error ?? new Error("Application not found")} />;
  const a = w.application;
  const c = w.compensation;
  const open = ["submitted", "assessing", "under_review"].includes(a.status);
  return (
    <>
      <PageHeader eyebrow="Application" title={w.job.title}
        subtitle={<>Applied {date(a.submitted_at)} · <Link className="text-primary hover:underline" href={w.links.job}>View job</Link>{w.project && <> · Project: {w.project.name}</>}</>}
        actions={<StatusBadge status={a.status} />} />
      <FadeIn className="space-y-6">
        <Card className="space-y-4">
          <Progress p={a.progress} />
          <Callout tone={a.status === "rejected" ? "neutral" : "info"} title="Next step" icon={ArrowRight}
            action={w.next_action.link ? <LinkButton size="sm" href={w.next_action.link}>Go</LinkButton> : undefined}>
            {w.next_action.label}
            {a.status === "rejected" && a.decision_reason && <span className="mt-1 block text-muted">Reason: {a.decision_reason}</span>}
          </Callout>
          {w.evergreen_note && <p className="text-sm text-muted" data-testid="evergreen-note">{w.evergreen_note}</p>}
          <ExpandableJobDescription job={w.job} />
        </Card>

        <div className="grid gap-6 lg:grid-cols-[1fr_340px]">
          <div className="space-y-6">
            <section id="steps" className="space-y-3">
              <SectionHeader title="Assessments and interviews" description="Each step is a snapshot of the version this job required when you applied." />
              {app && app.steps.length === 0 && w.interviews.length === 0 && <p className="text-sm text-muted">This job has no assessment or interview steps.</p>}
              {appError && !app && (
                <div className="space-y-2"><ErrorBox error={appError} /><Button size="sm" variant="secondary" onClick={() => refetchApp()}>Reload assessments</Button></div>
              )}
              {app?.steps.map((s) => <StepRow key={s.requirement_id} step={s} canStart={app.status === "assessing" || (app.status === "under_review" && s.status === "expired")} />)}
              {w.interviews.map((r) => <InterviewRequirementRow key={r.requirement_id} req={r} canStart={open} />)}
              {w.reused_qualifications.length > 0 && (
                <p className="flex flex-wrap items-center gap-1.5 text-sm text-muted"><Sparkles className="size-4 text-success" aria-hidden />Reused: {w.reused_qualifications.map((q) => <Badge key={q.name} tone="success">{q.name}</Badge>)}</p>
              )}
            </section>

            <section className="space-y-3">
              <SectionHeader title="Timeline" />
              {a.timeline.length === 0 ? <p className="text-sm text-muted">No events yet.</p> : (
                <ol className="relative space-y-3 border-l border-border pl-4 text-sm">
                  {a.timeline.map((t, i) => (
                    <li key={`${t.at}-${i}`} className="relative">
                      <span className="absolute -left-[21px] top-1.5 size-2.5 rounded-full border-2 border-surface bg-primary" aria-hidden />
                      <p className="font-medium">{t.label}</p><p className="text-xs text-muted">{dateTime(t.at)}</p>
                    </li>
                  ))}
                </ol>
              )}
            </section>
          </div>

          <aside className="space-y-4">
            <Card data-testid="compensation">
              <SectionHeader as="h3" className="mb-3" title="Pay" />
              <dl className="space-y-3 text-sm">
                <div><dt className="text-muted">{c.advertised.label}</dt><dd className="tnum font-medium">{money(c.advertised.min, c.advertised.max, c.advertised.currency, c.advertised.unit)}</dd></div>
                {c.offer && <div><dt className="text-muted">{c.offer.label}</dt><dd className="tnum font-medium">{rateText(c.offer)} <StatusBadge status={c.offer.status} /></dd></div>}
                {c.project_terms && <div><dt className="text-muted">{c.project_terms.label} (v{c.project_terms.version})</dt><dd className="tnum font-medium">{rateText(c.project_terms)} <Badge tone={c.project_terms.status === "accepted" ? "success" : "info"}>{c.project_terms.status}</Badge></dd></div>}
              </dl>
              <p className="mt-3 text-xs text-muted">{c.note}</p>
            </Card>
            <Card>
              <SectionHeader as="h3" className="mb-2" title="Onboarding" />
              {w.onboarding.ready ? <p className="text-sm text-success">Platform onboarding complete.</p> : (
                <ul className="list-disc space-y-1 pl-5 text-sm">{w.onboarding.outstanding.map((b) => <li key={b.code}>{b.message}</li>)}</ul>
              )}
              <p className="mt-2 text-xs text-muted">{w.onboarding.platform_note}</p>
              {w.project?.hub_link && <LinkButton className="mt-3" size="sm" variant="secondary" href={w.project.hub_link}>Open {w.project.name}</LinkButton>}
            </Card>
            {open && <Button variant="ghost" size="sm" loading={withdraw.isPending} onClick={() => confirm("Withdraw this application?") && withdraw.mutate()}>Withdraw application</Button>}
          </aside>
        </div>

        {w.referral && (
          <Card className="flex flex-wrap items-center justify-between gap-3" data-testid="application-referral">
            <div className="flex items-start gap-3">
              <Link2 className="mt-0.5 size-5 text-primary" aria-hidden />
              <div><p className="font-medium">Know someone who fits this job?</p><p className="text-sm text-muted">{w.referral.rule}</p></div>
            </div>
            <Button variant="secondary" size="sm" loading={refer.isPending} onClick={() => refer.mutate()}><Copy className="size-4" aria-hidden />Copy my referral link</Button>
          </Card>
        )}
      </FadeIn>
    </>
  );
}
