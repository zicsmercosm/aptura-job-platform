"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, CircleDashed } from "lucide-react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { JobDescription } from "@/components/job-description";
import { Badge, Button, Card, ErrorBox, LinkButton, PageSkeleton, SectionHeader, StatusBadge } from "@/components/ui";
import { api, post } from "@/lib/api";
import { useMe } from "@/lib/auth";
import { money } from "@/lib/format";
import { currentRef } from "@/lib/ref";
import { toast } from "sonner";
import type { Application, Job, Profile } from "@/lib/types";

export function JobDetail({ id, inPortal }: { id: string; inPortal?: boolean }) {
  const { data: me } = useMe();
  const isExpert = !!me?.roles.includes("expert");
  const qc = useQueryClient();
  const router = useRouter();
  const { data: job, isLoading, error } = useQuery({ queryKey: ["job", id], queryFn: () => api<Job>(`/jobs/${id}`) });
  const { data: profile } = useQuery({ queryKey: ["profile"], queryFn: () => api<Profile>("/me/profile"), enabled: isExpert });
  const apply = useMutation({
    mutationFn: () => post<Application>(`/jobs/${id}/apply`, { ref: currentRef() }),
    onSuccess: (app) => {
      qc.invalidateQueries();
      router.push(`/expert/applications/${app.id}`);
    },
  });
  const refer = useMutation({
    mutationFn: () => post<{ path: string }>(`/me/referral-links/${id}`),
    onSuccess: async (r) => {
      const url = `${window.location.origin}${r.path}`;
      try { await navigator.clipboard.writeText(url); toast.success("Referral link copied", { description: url }); }
      catch { toast.success("Your referral link", { description: url }); }
    },
    onError: (e) => toast.error((e as Error).message),
  });
  if (isLoading) return <PageSkeleton label="Loading job" rows={2} />;
  if (error || !job) return <ErrorBox error={error ?? new Error("Job not found")} />;
  const carried = job.steps.filter((s) => s.carried_over).length;
  const confirmed = !!profile?.profile_confirmed_at;

  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_320px]">
      <div className="space-y-6">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={job.job_type === "evergreen" ? "info" : "success"}>{job.job_type === "evergreen" ? "Talent pool" : "Project role"}</Badge>
            {job.domain && <Badge>{job.domain}</Badge>}
            {job.visibility === "internal" && <Badge tone="warning">Internal: existing experts</Badge>}
            {job.visibility === "invite_only" && <Badge tone="warning">By invitation</Badge>}
          </div>
          <h1 className="mt-3 text-[26px] font-semibold leading-tight tracking-tight">{job.title}</h1>
          <p className="mt-2 leading-relaxed text-muted">{job.summary}</p>
        </div>
        <JobDescription job={job} />
        <Card>
          <SectionHeader className="mb-4" title="Application steps" description="What happens after you apply." />
          <ol className="space-y-3 text-sm">
            <li className="flex gap-3"><CheckCircle2 className="size-5 shrink-0 text-success" /><span>Profile from your CV {confirmed && <Badge tone="success">Done</Badge>}</span></li>
            {job.steps.map((s) => (
              <li key={s.version_id} className="flex gap-3">
                {s.carried_over ? <CheckCircle2 className="size-5 shrink-0 text-success" /> : <CircleDashed className="size-5 shrink-0 text-muted" />}
                <div>
                  <p className="font-medium">{s.name} {s.carried_over && <Badge tone="success">Already passed – carried over</Badge>}</p>
                  <p className="text-muted">
                    {s.kind === "quiz" ? "Quiz" : s.kind === "written" ? "Written answers" : "Quiz and written answers"} · {s.question_count} questions
                    {s.time_limit_minutes ? ` · ${s.time_limit_minutes} min` : ""} · pass mark {s.passing_score}% · {s.max_attempts} attempt{s.max_attempts > 1 ? "s" : ""}
                  </p>
                </div>
              </li>
            ))}
            {(job.interview_steps ?? []).map((i) => (
              <li key={i.version_id} className="flex gap-3">
                {i.carried_over ? <CheckCircle2 className="size-5 shrink-0 text-success" /> : <CircleDashed className="size-5 shrink-0 text-muted" />}
                <div>
                  <p className="font-medium">Interview: {i.name} <span className="font-normal text-muted">v{i.version}</span> {i.carried_over && <Badge tone="success">Already passed: reused</Badge>}</p>
                  <p className="text-muted">{i.question_count} questions{i.duration_minutes ? ` · ${i.duration_minutes} min` : ""} · {i.answer_formats.join(" or ")} answers · reviewed by a person</p>
                </div>
              </li>
            ))}
            <li className="flex gap-3"><CircleDashed className="size-5 shrink-0 text-muted" /><span>Review by our team, then onboarding (identity check and agreement), if not done already</span></li>
          </ol>
        </Card>
      </div>
      <aside className="space-y-4">
        <Card className="lg:sticky lg:top-20">
          <p className="tnum text-2xl font-semibold tracking-tight">{money(job.pay_min, job.pay_max, job.currency, job.pay_unit)}</p>
          {job.job_type === "evergreen" && <p className="text-xs text-muted">Indicative range. Joining the pool doesn&apos;t guarantee work.</p>}
          <dl className="mt-4 space-y-2 border-t border-border pt-4 text-sm">
            <div className="flex justify-between"><dt className="text-muted">Location</dt><dd>{job.location}</dd></div>
            {job.weekly_hours && <div className="flex justify-between"><dt className="text-muted">Hours</dt><dd>{job.weekly_hours}</dd></div>}
            {job.skills.length > 0 && <div className="pt-2"><dt className="text-muted">Skills</dt><dd className="mt-1 flex flex-wrap gap-1">{job.skills.map((s) => <Badge key={s}>{s}</Badge>)}</dd></div>}
          </dl>
          <div className="mt-5 space-y-2">
            {job.my_application ? (
              <>
                <p className="text-sm">You applied <StatusBadge status={job.my_application.status} /></p>
                <LinkButton className="w-full" href={`/expert/applications/${job.my_application.id}`}>View application</LinkButton>
              </>
            ) : !me ? (
              <>
                <LinkButton className="w-full" href={`/register?next=/jobs/${job.id}`}>Create profile to apply</LinkButton>
                <LinkButton className="w-full" variant="secondary" href={`/login?next=/jobs/${job.id}`}>I have an account</LinkButton>
              </>
            ) : !isExpert ? (
              <p className="text-sm text-muted" data-testid="staff-job-note">
                You&apos;re signed in as staff.{" "}
                {job.can_manage
                  ? <Link className="text-primary" href={`/ops/jobs/${job.id}`}>Manage this job</Link>
                  : "This job belongs to a project you don't manage."}
              </p>
            ) : !confirmed ? (
              <>
                <p className="text-sm text-muted">Upload your CV and confirm your profile first. You only do this once.</p>
                <LinkButton className="w-full" href={`/expert/profile?next=${inPortal ? `/expert/jobs/${job.id}` : `/jobs/${job.id}`}`}>Set up my profile</LinkButton>
              </>
            ) : (
              <>
                <Button className="w-full" loading={apply.isPending} onClick={() => apply.mutate()}>
                  {carried === job.steps.length && carried > 0 ? "Apply in one click" : "Apply with my profile"}
                </Button>
                {carried > 0 && <p className="text-xs text-success">{carried} of {job.steps.length} step(s) already done</p>}
              </>
            )}
            <ErrorBox error={apply.error} />
            {isExpert && confirmed && job.visibility !== "invite_only" && (
              <Button variant="ghost" size="sm" className="w-full" loading={refer.isPending} onClick={() => refer.mutate()} data-testid="refer">Refer someone (copy my link)</Button>
            )}
          </div>
        </Card>
      </aside>
    </div>
  );
}
