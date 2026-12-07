"use client";
import { CheckCircle2, ChevronDown } from "lucide-react";
import { useState } from "react";
import { Reveal } from "@/components/motion";
import { Badge, Card, SectionHeader } from "@/components/ui";
import type { Job, JobDetails } from "@/lib/types";

const has = (d: JobDetails | undefined) => !!d && Object.entries(d).some(([k, v]) => !["ai_assisted", "human_reviewed"].includes(k) && (Array.isArray(v) ? v.length > 0 : !!v));

function List({ items }: { items?: string[] }) {
  if (!items?.length) return null;
  return <ul className="list-disc space-y-1 pl-5 text-sm leading-relaxed">{items.map((r) => <li key={r}>{r}</li>)}</ul>;
}

/** Structured job description. Falls back to the free-text description and requirements for older jobs. */
export function JobDescription({ job, compact }: { job: Pick<Job, "description" | "requirements" | "details" | "interview_steps">; compact?: boolean }) {
  const d = job.details;
  if (!has(d)) {
    return (
      <div className="space-y-4">
        {job.description && <Card><SectionHeader className="mb-2" title="About the work" /><p className="whitespace-pre-line text-sm leading-relaxed">{job.description}</p></Card>}
        {job.requirements.length > 0 && <Card><SectionHeader className="mb-2" title="Requirements" /><List items={job.requirements} /></Card>}
      </div>
    );
  }
  const block = (title: string, body: React.ReactNode) => body ? <section className="space-y-1.5"><h3 className="text-sm font-semibold">{title}</h3>{body}</section> : null;
  return (
    <Card className="space-y-5" data-testid="job-description">
      {/* Per section: legacy free text fills any structured section that is still empty. */}
      {(d!.overview || job.description) && <p className="whitespace-pre-line text-sm leading-relaxed">{d!.overview || job.description}</p>}
      {block("Project context", d!.project_context ? <p className="whitespace-pre-line text-sm leading-relaxed text-muted">{d!.project_context}</p> : null)}
      {block("What you'll do", d!.responsibilities?.length ? <List items={d!.responsibilities} /> : null)}
      <div className="grid gap-5 sm:grid-cols-2">
        {block("You must have", d!.mandatory_qualifications?.length ? <List items={d!.mandatory_qualifications} />
          : job.requirements.length ? <List items={job.requirements} /> : null)}
        {block("Nice to have", d!.preferred_qualifications?.length ? <List items={d!.preferred_qualifications} /> : null)}
      </div>
      {!compact && (job.interview_steps?.length ?? 0) > 0 && block("Required interviews", (
        <ul className="space-y-1 text-sm">{job.interview_steps!.map((i) => (
          <li key={i.version_id} className="flex flex-wrap items-center gap-2">
            {i.carried_over && <CheckCircle2 className="size-4 text-success" aria-hidden />}{i.name} <span className="text-muted">v{i.version}{i.duration_minutes ? ` · ${i.duration_minutes} min` : ""}</span>
            {i.carried_over && <Badge tone="success">Already passed</Badge>}
          </li>))}
        </ul>))}
      <div className="grid gap-5 sm:grid-cols-2">
        {block("Commitment", d!.commitment ? <p className="text-sm">{d!.commitment}</p> : null)}
        {block("Pay and payment schedule", d!.compensation_note || d!.payment_schedule ? <p className="text-sm">{[d!.compensation_note, d!.payment_schedule].filter(Boolean).join(" ")}</p> : null)}
      </div>
      {block("Recruitment and onboarding", d!.process?.length ? <ol className="list-decimal space-y-1 pl-5 text-sm">{d!.process.map((p) => <li key={p}>{p}</li>)}</ol> : null)}
    </Card>
  );
}

/** Collapsible version for the application workspace. */
export function ExpandableJobDescription({ job }: { job: Job }) {
  const [open, setOpen] = useState(false);
  return (
    <div>
      <button type="button" aria-expanded={open} onClick={() => setOpen((o) => !o)} className="flex items-center gap-1.5 text-sm font-medium text-primary hover:underline">
        <ChevronDown className={`size-4 transition-transform ${open ? "rotate-180" : ""}`} aria-hidden />{open ? "Hide job description" : "Show job description"}
      </button>
      <Reveal show={open}><div className="pt-3"><JobDescription job={job} compact /></div></Reveal>
    </div>
  );
}
