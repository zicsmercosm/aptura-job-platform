"use client";
import { useQuery } from "@tanstack/react-query";
import { BookOpen, CheckCircle2, CircleDashed, ExternalLink, FileText, GraduationCap, LifeBuoy, Lightbulb, Megaphone, PlayCircle } from "lucide-react";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, use } from "react";
import { InterviewRequirementRow } from "@/components/interview-requirement";
import { FadeIn, SwapPanel } from "@/components/motion";
import { ProjectCard } from "@/components/project-card";
import { StepRow } from "@/components/step-runner";
import { Badge, Callout, Card, Empty, ErrorBox, LinkButton, PageHeader, PageSkeleton, SectionHeader, StatusBadge, TabBar } from "@/components/ui";
import { api } from "@/lib/api";
import { useMyProjects } from "@/lib/expert-queries";
import { amount, date, label } from "@/lib/format";
import type { InterviewRequirementOut } from "@/lib/types";

type Res = { id: string; kind: string; title: string; body: string; url: string | null; pinned: boolean; file: { filename: string; size_bytes: number } | null; updated_at: string | null };
type Terms = { version: number; role?: string; rate: string | null; currency: string; rate_unit: string; weekly_hours: number | null; notes?: string; status?: string; accepted_at: string | null };
type Workspace = {
  project: { id: string; name: string; client: string | null; description: string; status: string; start_date: string | null; end_date: string | null; payment_frequency: string };
  membership: { id: string; status: string; audience: "team" | "applicant"; audience_note: string | null };
  terms: { current: Terms | null; history: Terms[]; payment_schedule: string; note: string };
  onboarding: { checklist: { label: string; done: boolean | null; scope: "platform" | "project"; link: string }[]; ready_for_assignment: boolean;
    declarations: { key: string; text: string; made: boolean }[]; policies: { id: string; label: string }[] };
  qualifications: { assessments: { requirement_id: string; name: string; status: string; carried_over: boolean; score: number | null }[]; interviews: InterviewRequirementOut[] };
  resources: Record<string, Res[]>;
  proposal_forms: { id: string; title: string; version: number; link: string }[];
  earnings: { available: boolean; records: { id: string; week_start: string; minutes: number | null; amount: string; currency: string; status: string; payment_status: string; simulated: boolean }[]; note: string };
  support: { link: string; assistant: string };
};

type Tab = "overview" | "onboarding" | "resources" | "qualifications" | "earnings" | "support";
const TABS: { value: Tab; label: string }[] = [
  { value: "overview", label: "Overview" }, { value: "onboarding", label: "Onboarding" }, { value: "resources", label: "Resources" },
  { value: "qualifications", label: "Qualifications" }, { value: "earnings", label: "Earnings" }, { value: "support", label: "Support" },
];
const ORDER = ["announcement", "introduction", "instructions", "training", "example", "external_workspace", "document", "video", "working_policy", "payment_policy", "faq"];
const KIND_LABEL: Record<string, string> = {
  announcement: "Announcements", introduction: "Introduction", instructions: "Instructions", training: "Training", example: "Approved examples",
  external_workspace: "Workspace", document: "Documents", video: "Videos", working_policy: "Working policy", payment_policy: "Payment policy", faq: "FAQs",
};
const KIND_ICON: Record<string, React.ComponentType<{ className?: string }>> = {
  announcement: Megaphone, video: PlayCircle, document: FileText, training: GraduationCap, example: Lightbulb, instructions: BookOpen,
};

function Resource({ r }: { r: Res }) {
  const Icon = KIND_ICON[r.kind];
  return (
    <Card id={`resource-${r.id}`} className={r.kind === "announcement" ? "border-l-4 border-l-primary" : ""} data-testid="hub-resource">
      <p className="flex items-center gap-2 font-medium">{Icon && <Icon className="size-4" />}{r.title} {r.pinned && <Badge tone="info">Pinned</Badge>}</p>
      {r.body && (r.kind === "faq" ? <details className="mt-1 text-sm"><summary className="cursor-pointer text-muted">Answer</summary><p className="mt-1 whitespace-pre-line">{r.body}</p></details>
        : <p className="mt-1 whitespace-pre-line text-sm">{r.body}</p>)}
      {r.url && <a className="mt-2 inline-flex items-center gap-1 text-sm text-primary hover:underline" href={r.url} target="_blank" rel="noopener noreferrer">{r.kind === "external_workspace" ? "Open workspace" : "Open link"} <ExternalLink className="size-3.5" /></a>}
      {r.file && <a className="mt-2 block text-sm text-primary hover:underline" href={`/api/v1/hub-resources/${r.id}/download`}>{r.file.filename} ({Math.ceil(r.file.size_bytes / 1024)} KB)</a>}
      {r.kind === "example" && <p className="mt-2 text-xs text-muted">Approved by ops as a general example. Real tasks differ.</p>}
    </Card>
  );
}

function TermsBlock({ t, note, schedule }: { t: Terms; note: string; schedule: string }) {
  return (
    <dl className="grid grid-cols-2 gap-3 text-sm sm:grid-cols-4">
      <div><dt className="text-muted">Rate</dt><dd className="tnum font-medium">{t.rate ? `${amount(t.rate, t.currency)} / ${t.rate_unit}` : "Not set"}</dd></div>
      <div><dt className="text-muted">Hours / week</dt><dd>{t.weekly_hours ?? "Flexible"}</dd></div>
      <div><dt className="text-muted">Terms</dt><dd>v{t.version} {t.status && <Badge tone={t.status === "accepted" ? "success" : "info"}>{t.status}</Badge>}</dd></div>
      <div><dt className="text-muted">Payment</dt><dd>{schedule}</dd></div>
      <p className="col-span-full text-xs text-muted">{note}</p>
    </dl>
  );
}

function Hub({ id }: { id: string }) {
  const router = useRouter();
  const params = useSearchParams();
  const tab = (TABS.some((t) => t.value === params.get("tab")) ? params.get("tab") : "overview") as Tab;
  const setTab = (t: Tab) => router.replace(`/expert/projects/${id}?tab=${t}`, { scroll: false });
  const q = useQuery({ queryKey: ["project-workspace", id], queryFn: () => api<Workspace>(`/me/projects/${id}/workspace`) });
  const mine = useMyProjects();
  if (q.isLoading) return <PageSkeleton label="Loading project" rows={3} />;
  if (q.error || !q.data) return <ErrorBox error={q.error ?? new Error("Project not found")} />;
  const w = q.data;
  const membership = mine.data?.find((m) => m.id === w.membership.id);
  const groups = ORDER.map((k) => [k, w.resources[k] ?? []] as const).filter(([, rs]) => rs.length);
  const done = w.onboarding.checklist.filter((c) => c.done).length;
  const counted = w.onboarding.checklist.filter((c) => c.done !== null).length;
  return (
    <>
      <PageHeader eyebrow="Project Hub" title={w.project.name}
        subtitle={<span className="flex flex-wrap items-center gap-2">{w.project.client ?? "Internal project"} <StatusBadge status={w.membership.status} /></span>} />
      {w.membership.audience_note && <Callout className="mb-4" tone="info">{w.membership.audience_note}</Callout>}
      <TabBar label="Project sections" value={tab} onChange={setTab} layoutId="hub-tab"
        items={TABS.filter((t) => t.value !== "earnings" || w.earnings.available)} />
      <SwapPanel id={tab} className="mt-6">
        {tab === "overview" && (
          <div className="space-y-6">
            {w.project.description && <Card><p className="whitespace-pre-line text-sm leading-relaxed">{w.project.description}</p>
              <p className="mt-3 text-xs text-muted">{w.project.start_date ? `Starts ${date(w.project.start_date)}` : ""}{w.project.end_date ? ` · ends ${date(w.project.end_date)}` : ""}</p></Card>}
            {w.terms.current && <Card><SectionHeader as="h3" className="mb-3" title="Your terms" /><TermsBlock t={w.terms.current} note={w.terms.note} schedule={w.terms.payment_schedule} /></Card>}
            <Card className="flex flex-wrap items-center justify-between gap-3">
              <div><p className="font-medium">Onboarding</p><p className="text-sm text-muted">{done} of {counted} steps done{w.onboarding.ready_for_assignment ? " · ready" : ""}</p></div>
              <LinkButton size="sm" variant="secondary" href={`/expert/projects/${id}?tab=onboarding`}>View checklist</LinkButton>
            </Card>
            {(w.resources.announcement ?? []).map((r) => <Resource key={r.id} r={r} />)}
            {w.proposal_forms.length > 0 && (
              <Card><SectionHeader as="h3" className="mb-2" title="Proposals" />
                <ul className="space-y-1 text-sm">{w.proposal_forms.map((f) => <li key={f.id}><Link className="text-primary hover:underline" href={f.link}>{f.title}</Link> <span className="text-muted">v{f.version}</span></li>)}</ul>
              </Card>
            )}
          </div>
        )}
        {tab === "onboarding" && (
          <div className="space-y-6">
            <Card>
              <SectionHeader as="h3" className="mb-3" title="Checklist" description="Platform steps are done once and reused for every project. Project steps are specific to this project." />
              <ul className="space-y-2.5 text-sm" data-testid="onboarding-checklist">
                {w.onboarding.checklist.map((c) => (
                  <li key={c.label} className="flex items-start gap-2.5">
                    {c.done ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden /> : <CircleDashed className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />}
                    <span className="flex-1">{c.label} <Badge tone={c.scope === "platform" ? "neutral" : "info"}>{c.scope}</Badge></span>
                    {!c.done && <Link className="text-primary hover:underline" href={c.link}>{c.done === null ? "Open" : "Go"}</Link>}
                  </li>
                ))}
              </ul>
            </Card>
            {membership && <ProjectCard m={membership} />}
            {w.onboarding.policies.length > 0 && (
              <Card><SectionHeader as="h3" className="mb-2" title="Project policies" />
                <ul className="list-disc space-y-1 pl-5 text-sm">{w.onboarding.policies.map((p) => <li key={p.id}>{p.label}</li>)}</ul></Card>
            )}
            {w.terms.history.length > 1 && (
              <Card><SectionHeader as="h3" className="mb-2" title="Terms history" description="Accepted terms are kept as they were; a later change creates a new version." />
                <ul className="space-y-1 text-sm">{w.terms.history.map((t) => <li key={t.version}>v{t.version}: {t.rate ? `${amount(t.rate, t.currency)} / ${t.rate_unit}` : "no rate"} {t.accepted_at ? `· accepted ${date(t.accepted_at)}` : "· not accepted"}</li>)}</ul></Card>
            )}
          </div>
        )}
        {tab === "resources" && (!groups.length ? <Empty title="Nothing here yet">Ops will add instructions, training and documents.</Empty> : (
          <div className="space-y-6">
            {groups.map(([kind, rs]) => (
              <section key={kind}>
                <h2 className="mb-2 text-sm font-semibold uppercase tracking-wide text-muted">{KIND_LABEL[kind] ?? label(kind)}</h2>
                <div className="space-y-3">{rs.map((r) => <Resource key={r.id} r={r} />)}</div>
              </section>
            ))}
          </div>
        ))}
        {tab === "qualifications" && (
          <div className="space-y-3">
            {w.qualifications.assessments.length === 0 && w.qualifications.interviews.length === 0 && <Empty title="No project tests">This project has no tests or interviews.</Empty>}
            {w.qualifications.assessments.map((s) => <StepRow key={s.requirement_id} step={s} canStart={w.membership.status === "requirements_pending" || s.status === "expired"} />)}
            {w.qualifications.interviews.map((r) => <InterviewRequirementRow key={r.requirement_id} req={r} canStart={w.membership.status === "requirements_pending" || (w.membership.status === "ready" && r.status === "expired")} />)}
          </div>
        )}
        {tab === "earnings" && w.earnings.available && (
          <Card>
            <SectionHeader as="h3" className="mb-3" title="Earnings on this project" action={<LinkButton size="sm" variant="ghost" href="/expert/earnings">All earnings</LinkButton>} />
            {w.earnings.records.length === 0 ? <p className="text-sm text-muted">No work recorded yet.</p> : (
              <ul className="divide-y divide-border text-sm">
                {w.earnings.records.map((r) => (
                  <li key={r.id} className="flex flex-wrap items-center justify-between gap-2 py-2">
                    <span>Week of {date(r.week_start)}{r.minutes != null ? ` · ${(r.minutes / 60).toFixed(1)} h` : ""}</span>
                    <span className="flex items-center gap-2"><span className="tnum font-medium">{amount(r.amount, r.currency)}</span><StatusBadge status={r.payment_status} />{r.simulated && <Badge>Simulated data</Badge>}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 text-xs text-muted">{w.earnings.note}</p>
          </Card>
        )}
        {tab === "support" && (
          <Card className="space-y-3">
            <p className="flex items-center gap-2 font-medium"><LifeBuoy className="size-4" aria-hidden />Need help with this project?</p>
            <p className="text-sm text-muted">{w.support.assistant} (the Help button) for instructions, deadlines and where things are. For anything else, contact a person.</p>
            <LinkButton size="sm" href={w.support.link}>Contact support</LinkButton>
          </Card>
        )}
      </SwapPanel>
    </>
  );
}

export default function ProjectHub({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return <Suspense fallback={<PageSkeleton label="Loading project" rows={3} />}><FadeIn><Hub id={id} /></FadeIn></Suspense>;
}
