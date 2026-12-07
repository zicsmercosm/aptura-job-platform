"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { use, useState } from "react";
import { toast } from "sonner";
import { OfferModal } from "@/components/offer-modal";
import { ProfileSummary } from "@/components/profile-summary";
import { ReasonModal } from "@/components/reason-modal";
import { InterviewPicker } from "@/components/interview-picker";
import { JdEditor } from "@/components/jd-editor";
import { Reveal } from "@/components/motion";
import { SourcingPanel } from "@/components/sourcing-panel";
import { Badge, Button, Card, Empty, ErrorBox, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import { date, money } from "@/lib/format";
import type { Application, InterviewRequirementOut, Job, JobDetails, Profile } from "@/lib/types";

const JOB_KEYS = ["job_type", "project_id", "pool_id", "title", "summary", "description", "requirements", "skills", "domain",
  "pay_min", "pay_max", "pay_unit", "currency", "location", "weekly_hours", "visibility"] as const;

/** Edits the structured description and required interviews. Assessment steps are kept as they are (they lock once
 * people apply); interview changes apply to new applicants only. */
function DescriptionPanel({ j }: { j: Job }) {
  const qc = useQueryClient();
  const [open, setOpen] = useState(false);
  const [details, setDetails] = useState<JobDetails>(j.details ?? {});
  const [interviews, setInterviews] = useState<string[]>((j.interview_steps ?? []).map((i) => i.version_id));
  const body = () => ({ ...Object.fromEntries(JOB_KEYS.map((k) => [k, j[k]])), pay_min: j.pay_min ? Number(j.pay_min) : null,
    pay_max: j.pay_max ? Number(j.pay_max) : null, assessment_version_ids: j.steps.map((s) => s.version_id) });
  const save = useMutation({
    mutationFn: () => put<Job>(`/ops/jobs/${j.id}`, { ...body(), details, interview_version_ids: interviews }),
    onSuccess: (n) => { qc.setQueryData(["ops-job", j.id], n); toast.success("Job description saved"); setOpen(false); },
    onError: (e) => toast.error((e as Error).message),
  });
  return (
    <Card className="mb-6 space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="font-semibold">Job description and interviews</h2>
          <p className="text-sm text-muted">{j.details?.overview ? "Structured description set" : "No structured description yet"}
            {(j.interview_steps ?? []).length > 0 && <> · interviews: {(j.interview_steps ?? []).map((i) => <Badge key={i.version_id} className="ml-1">{i.name} v{i.version}</Badge>)}</>}
            {j.details?.ai_assisted && !j.details?.human_reviewed && <Badge tone="warning" className="ml-1">AI draft not reviewed</Badge>}</p>
        </div>
        <Button size="sm" variant="secondary" onClick={() => setOpen((o) => !o)} aria-expanded={open}>{open ? "Cancel" : "Edit"}</Button>
      </div>
      <Reveal show={open}>
        <div className="space-y-5 pt-2">
          <JdEditor value={details} onChange={setDetails} draftInput={() => ({ ...body(), interview_version_ids: interviews })} />
          <div className="space-y-2"><h3 className="text-sm font-semibold">Required interviews</h3><InterviewPicker value={interviews} onChange={setInterviews} /></div>
          <div className="flex justify-end"><Button loading={save.isPending} onClick={() => save.mutate()}>Save</Button></div>
        </div>
      </Reveal>
    </Card>
  );
}

function InterviewBadges({ steps }: { steps?: InterviewRequirementOut[] }) {
  if (!steps?.length) return null;
  return <>{steps.map((i) => <Badge key={i.requirement_id} tone={i.status === "satisfied" ? "success" : i.status === "failed" ? "danger" : "info"}>{i.name.split(" ")[0]} {i.status === "satisfied" ? "✓" : i.status.replace("_", " ")}</Badge>)}</>;
}

type Applicant = {
  application: Application; expert: Profile; has_integrity_flags: boolean;
  readiness: { ready: boolean; offer: string; identity: string; msa: string };
};

export default function OpsJob({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const job = useQuery({ queryKey: ["ops-job", id], queryFn: () => api<Job>(`/ops/jobs/${id}`) });
  const apps = useQuery({ queryKey: ["applicants", id], queryFn: () => api<Applicant[]>(`/ops/jobs/${id}/applications`), refetchInterval: 4000 });
  const [selected, setSelected] = useState<string | null>(null);
  const status = useMutation({
    mutationFn: (action: "publish" | "close") => post<Job>(`/ops/jobs/${id}/${action}`),
    onSuccess: (j) => { qc.setQueryData(["ops-job", id], j); toast.success(j.status === "published" ? "Job published" : "Job closed"); },
    onError: (e) => toast.error((e as Error).message),
  });

  if (job.isLoading) return <Spinner />;
  if (job.error || !job.data) return <ErrorBox error={job.error} />;
  const j = job.data;
  const current = apps.data?.find((a) => a.application.id === selected) ?? null;

  return (
    <>
      <PageHeader
        title={j.title}
        subtitle={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={j.status} /><Badge tone={j.job_type === "evergreen" ? "info" : "success"}>{j.job_type === "evergreen" ? "Evergreen" : `Project: ${j.project_name}`}</Badge>{money(j.pay_min, j.pay_max, j.currency, j.pay_unit)}{j.published_at && ` · published ${date(j.published_at)}`}</span>}
        actions={<>
          {j.status !== "published" && <Button loading={status.isPending} onClick={() => status.mutate("publish")}>Publish</Button>}
          {j.status === "published" && <Button variant="secondary" loading={status.isPending} onClick={() => status.mutate("close")}>Close job</Button>}
          <Link className="self-center text-sm text-primary hover:underline" href={`/jobs/${j.id}`} target="_blank">View public page</Link>
        </>}
      />
      <Card className="mb-6">
        <p className="text-sm">{j.summary}</p>
        <div className="mt-3 flex flex-wrap gap-2 text-sm">
          <span className="text-muted">Steps:</span>
          {j.steps.length === 0 ? <span>None (straight to review)</span> : j.steps.map((s) => <Badge key={s.version_id}>{s.name} v{s.version} · pass {s.passing_score}%</Badge>)}
        </div>
      </Card>

      <DescriptionPanel key={j.id} j={j} />
      <details className="mb-6" data-testid="sourcing-details">
        <summary className="mb-3 cursor-pointer text-lg font-semibold">Sourcing: invitations, links and funnel <Badge tone={j.visibility === "public" ? "neutral" : "warning"}>{j.visibility.replace("_", " ")}</Badge></summary>
        <SourcingPanel jobId={j.id} published={j.status === "published"} />
      </details>
      <h2 className="mb-3 text-lg font-semibold">Applicants ({apps.data?.length ?? 0})</h2>
      {apps.isLoading ? <Spinner /> : !apps.data?.length ? <Empty title="No applicants yet">Applicants appear here as soon as they apply.</Empty> : (
        <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_minmax(0,1.1fr)]">
          <div className="overflow-hidden rounded-xl border border-border bg-surface">
            <table className="w-full text-sm">
              <thead className="bg-surface-2 text-left text-xs uppercase text-muted"><tr><th className="px-4 py-2">Expert</th><th className="px-4 py-2">Steps</th><th className="px-4 py-2">Status</th></tr></thead>
              <tbody>
                {apps.data.map((a) => (
                  <tr key={a.application.id} onClick={() => setSelected(a.application.id)} data-testid="applicant-row"
                    className={`cursor-pointer border-t border-border hover:bg-surface-2/50 ${selected === a.application.id ? "bg-info-soft/60" : ""}`}>
                    <td className="px-4 py-3">
                      <p className="font-medium">{a.expert.full_name} {a.has_integrity_flags && <Badge tone="danger">Flag</Badge>}</p>
                      <p className="text-xs text-muted">{a.expert.headline} · applied {date(a.application.submitted_at)}</p>
                    </td>
                    <td className="px-4 py-3">
                      <div className="flex flex-wrap gap-1">{a.application.steps.map((s) => <Badge key={s.requirement_id} tone={s.status === "satisfied" ? "success" : s.status === "failed" ? "danger" : "neutral"}>{s.latest_attempt?.final_score ?? s.latest_attempt?.auto_score ?? "–"}{s.carried_over && " ↺"}</Badge>)}<InterviewBadges steps={(a.application as Application & { interview_steps?: InterviewRequirementOut[] }).interview_steps} /></div>
                    </td>
                    <td className="px-4 py-3"><StatusBadge status={a.application.status} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          {current ? <ApplicantPanel a={current} job={j} /> : <Card className="text-sm text-muted">Select an applicant to see their parsed CV, analysis, scores and decision options.</Card>}
        </div>
      )}
    </>
  );
}

function ApplicantPanel({ a, job }: { a: Applicant; job: Job }) {
  const qc = useQueryClient();
  const [modal, setModal] = useState<"reject" | "reopen" | "offer" | null>(null);
  const refresh = () => qc.invalidateQueries({ queryKey: ["applicants", job.id] });
  const decide = useMutation({
    mutationFn: (b: { decision: string; reason?: string }) => post(`/ops/applications/${a.application.id}/decision`, b),
    onSuccess: (_, b) => { toast.success(b.decision === "accept" ? "Accepted into the talent pool" : b.decision === "reject" ? "Application rejected" : "Application reopened"); setModal(null); refresh(); },
    onError: (e) => toast.error((e as Error).message),
  });
  const app = a.application;
  return (
    <Card className="space-y-5" data-testid="applicant-panel">
      <div className="flex items-start justify-between gap-3">
        <div>
          <Link href={`/ops/experts/${a.expert.id}`} className="text-lg font-semibold hover:text-primary">{a.expert.full_name}</Link>
          <p className="text-sm text-muted">{a.expert.email}</p>
        </div>
        <StatusBadge status={app.status} />
      </div>

      <div>
        <h4 className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Assessment steps</h4>
        {app.steps.length === 0 ? <p className="text-sm text-muted">No assessments on this job.</p> : (
          <ul className="space-y-2 text-sm">
            {app.steps.map((s) => (
              <li key={s.requirement_id} className="flex items-center justify-between gap-2 rounded-lg border border-border p-2.5">
                <div>
                  <p className="font-medium">{s.name}</p>
                  <p className="text-xs text-muted">{s.carried_over ? "Carried over from an earlier pass" : `Attempt ${s.attempts_used}/${s.max_attempts}`} · pass mark {s.passing_score}%</p>
                </div>
                <div className="flex items-center gap-2">
                  {s.latest_attempt && (s.latest_attempt.final_score ?? s.latest_attempt.auto_score) != null && <span className="font-semibold">{s.latest_attempt.final_score ?? s.latest_attempt.auto_score}%</span>}
                  <StatusBadge status={s.latest_attempt && !s.carried_over && s.status !== "satisfied" && s.status !== "failed" ? s.latest_attempt.status : s.status} />
                  {s.latest_attempt && ["auto_graded", "awaiting_review", "grading_failed"].includes(s.latest_attempt.status) && <Link className="text-xs text-primary hover:underline" href={`/ops/reviews/${s.latest_attempt.id}`}>Review</Link>}
                </div>
              </li>
            ))}
          </ul>
        )}
      </div>

      {app.decision_reason && <p className="rounded-lg bg-surface-2 p-2.5 text-sm"><span className="font-medium">Decision note:</span> {app.decision_reason}</p>}

      <div className="flex flex-wrap gap-2 border-y border-border py-4">
        {app.status === "under_review" && <>
          <Button variant="success" loading={decide.isPending} onClick={() => decide.mutate({ decision: "accept" })} data-testid="accept-application">Accept into pool</Button>
          <Button variant="danger" onClick={() => setModal("reject")}>Reject</Button>
        </>}
        {["assessing", "submitted"].includes(app.status) && <Button variant="danger" onClick={() => setModal("reject")}>Reject</Button>}
        {app.status === "rejected" && <Button variant="secondary" onClick={() => setModal("reopen")}>Reopen</Button>}
        {app.status === "accepted" && (a.readiness.offer === "none" || a.readiness.offer === "declined" || a.readiness.offer === "withdrawn" || a.readiness.offer === "expired"
          ? <Button onClick={() => setModal("offer")} data-testid="send-offer">Send offer</Button>
          : <div className="flex flex-wrap gap-2 text-sm"><span className="text-muted">Onboarding:</span><StatusBadge status={a.readiness.offer} /><span className="text-muted">ID</span><StatusBadge status={a.readiness.identity} /><span className="text-muted">MSA</span><StatusBadge status={a.readiness.msa} /></div>)}
        {app.status === "withdrawn" && <p className="text-sm text-muted">The expert withdrew this application.</p>}
      </div>

      <ProfileSummary p={a.expert} />

      <ReasonModal open={modal === "reject"} title={`Reject ${a.expert.full_name}?`} confirm="Reject application" loading={decide.isPending}
        onClose={() => setModal(null)} onConfirm={(reason) => decide.mutate({ decision: "reject", reason })} />
      <ReasonModal open={modal === "reopen"} title="Reopen application" confirm="Reopen" tone="primary" loading={decide.isPending}
        onClose={() => setModal(null)} onConfirm={(reason) => decide.mutate({ decision: "reopen", reason })} />
      <OfferModal open={modal === "offer"} onClose={() => setModal(null)} expertId={a.expert.id} applicationId={app.id} job={job} onSent={refresh} />
    </Card>
  );
}
