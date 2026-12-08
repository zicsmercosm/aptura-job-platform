"use client";
import { useQuery } from "@tanstack/react-query";
import {
  AlertOctagon, BadgeCheck, Briefcase, CalendarClock, CheckCircle2, ChevronRight, ClipboardCheck, FileWarning, FolderKanban, IdCard,
  LifeBuoy, Mail, Plus, ScanSearch, UserCheck, Users, type LucideIcon,
} from "lucide-react";
import Link from "next/link";
import { AnimatedProgress, StaggerGroup, StaggerItem } from "@/components/motion";
import { useProjectScope } from "@/components/project-scope";
import { Card, LinkButton, LoadError, PageHeader, PageSkeleton, SectionHeader, Stat } from "@/components/ui";
import { api } from "@/lib/api";
import { cn } from "@/lib/cn";

type D = {
  talent_pool: number; open_jobs: number; active_projects: number; staffed_experts: number;
  // A queue is null when it isn't part of the current view (platform queues while one project is selected).
  pipeline: Record<string, number>; attention: Record<string, number | null>;
  staffing_gaps: { id: string; name: string; assigned: number; capacity: number }[];
  queues?: { availability_reviews: number; support_open: number; integrity_open: number };
};

type Attention = { key: string; label: string; href: string; dest: string; icon: LucideIcon; tone: "warning" | "danger" | "info" };
const ATTENTION: Attention[] = [
  { key: "applications_to_review", label: "Applications ready for a decision", href: "/ops/jobs", dest: "Jobs", icon: UserCheck, tone: "warning" },
  { key: "assessments_to_review", label: "Assessments to review", href: "/ops/reviews", dest: "Assessment reviews", icon: ClipboardCheck, tone: "warning" },
  { key: "identity_to_review", label: "Identity documents to verify", href: "/ops/onboarding", dest: "Onboarding", icon: IdCard, tone: "warning" },
  { key: "offers_awaiting_expert", label: "Offers waiting on experts", href: "/ops/onboarding", dest: "Onboarding", icon: Mail, tone: "info" },
  { key: "cv_processing_failed", label: "CVs that failed processing", href: "/ops/talent", dest: "Talent pool", icon: FileWarning, tone: "danger" },
  { key: "integrity_flags", label: "Experts with duplicate-account signals", href: "/ops/talent", dest: "Talent pool", icon: ScanSearch, tone: "warning" },
  { key: "failed_background_jobs", label: "Failed background jobs", href: "/ops", dest: "Check worker logs", icon: AlertOctagon, tone: "danger" },
];

const PIPELINE: [string, string, "primary" | "success" | "muted" | "warning"][] = [
  ["In assessment", "assessing", "primary"], ["Under review", "under_review", "warning"], ["Accepted", "accepted", "success"], ["Declined / closed", "rejected", "muted"],
];

const TONE_ICON = { warning: "bg-warning-soft text-warning", danger: "bg-danger-soft text-danger", info: "bg-info-soft text-info" };

/** Exact totals from the dashboard endpoint; null while unknown so it never reads as zero. */
function OtherQueues({ counts, error }: { counts: D["queues"] | undefined; error: boolean }) {
  const queues = [
    { label: "Reduced-availability reviews", href: "/ops/capacity", icon: CalendarClock, count: counts?.availability_reviews ?? null, error },
    { label: "Open support requests", href: "/ops/support", icon: LifeBuoy, count: counts?.support_open ?? null, error },
    { label: "Submission signals to look at", href: "/ops/integrity", icon: ScanSearch, count: counts?.integrity_open ?? null, error },
  ];
  return (
    <Card className="p-0">
      <div className="px-5 pt-5"><SectionHeader title="Other queues" description="Workforce, support and submission-integrity work." /></div>
      <ul className="mt-3 divide-y divide-border border-t border-border">
        {queues.map((q) => (
          <li key={q.href}>
            <Link href={q.href} className="group flex items-center gap-3 px-5 py-3 text-sm transition-colors hover:bg-surface-2">
              <q.icon className="size-4 shrink-0 text-muted" aria-hidden />
              <span className="min-w-0 flex-1 truncate">{q.label}</span>
              <span className={cn("tnum text-sm font-semibold", q.count ? "text-foreground" : "text-subtle")}>
                {q.error ? <span className="text-xs font-normal text-danger">Unavailable</span> : q.count === null ? "…" : q.count}
              </span>
              <ChevronRight className="size-4 text-subtle transition-transform group-hover:translate-x-0.5" aria-hidden />
            </Link>
          </li>
        ))}
      </ul>
    </Card>
  );
}

export default function Dashboard() {
  const { selection, projectName, has } = useProjectScope();
  const { data, isLoading, isError, refetch } = useQuery({ queryKey: ["dashboard"], queryFn: () => api<D>("/ops/dashboard"), refetchInterval: 5000 });
  if (isLoading) return <PageSkeleton label="Loading dashboard" />;
  if (isError || !data) return <><PageHeader title="Operations" /><LoadError what="the dashboard" onRetry={() => refetch()} /></>;

  const items = ATTENTION.filter((a) => (data.attention[a.key] ?? 0) > 0);
  const totalAttention = items.reduce((n, a) => n + (data.attention[a.key] ?? 0), 0);
  const viewing = projectName ?? (selection === "platform" ? "Shared platform work" : "All your projects");
  const pipelineTotal = PIPELINE.reduce((n, [, k]) => n + (data.pipeline[k] ?? 0), 0);
  const seatsOpen = data.staffing_gaps.reduce((n, g) => n + (g.capacity - g.assigned), 0);

  return (
    <>
      <PageHeader title="Operations" eyebrow={viewing} subtitle="What needs attention right now. Counts update automatically."
        actions={<><LinkButton href="/ops/jobs/new" variant="secondary"><Plus aria-hidden />New job</LinkButton>{has("projects.create") && <LinkButton href="/ops/projects/new"><Plus aria-hidden />New project</LinkButton>}</>} />

      <StaggerGroup className="space-y-6">
        <StaggerItem className="grid grid-cols-2 gap-3 lg:grid-cols-4">
          <Stat label="Confirmed experts" value={data.talent_pool} icon={Users} href="/ops/talent" hint="Profiles confirmed by the expert" />
          <Stat label="Open jobs" value={data.open_jobs} icon={Briefcase} href="/ops/jobs" hint="Published and accepting applications" />
          <Stat label="Open projects" value={data.active_projects} icon={FolderKanban} href="/ops/projects" hint={seatsOpen > 0 ? `${seatsOpen} seat${seatsOpen === 1 ? "" : "s"} still to fill` : "All seats filled"} />
          <Stat label="Experts staffed" value={data.staffed_experts} icon={BadgeCheck} href="/ops/projects" hint="Assigned to at least one project" />
        </StaggerItem>

        <div className="grid gap-6 lg:grid-cols-5">
          <StaggerItem className="min-w-0 space-y-6 lg:col-span-3">
            <Card className="p-0" aria-labelledby="attention-h">
              <div className="flex items-start justify-between gap-3 px-5 pt-5">
                <SectionHeader id="attention-h" title="Needs attention" description={items.length ? `${totalAttention} item${totalAttention === 1 ? "" : "s"} across ${items.length} queue${items.length === 1 ? "" : "s"}` : "Every queue is clear."} />
              </div>
              {items.length === 0 ? (
                <div className="m-5 flex items-center gap-3 rounded-lg bg-success-soft px-4 py-3 text-sm text-foreground"><CheckCircle2 className="size-4 text-success" aria-hidden />Nothing waiting.</div>
              ) : (
                <ul className="mt-3 divide-y divide-border border-t border-border">
                  {items.map((a) => (
                    <li key={a.key}>
                      <Link href={a.href} className="group flex items-center gap-3 px-5 py-3 transition-colors hover:bg-surface-2">
                        <span className={cn("grid size-8 shrink-0 place-items-center rounded-lg", TONE_ICON[a.tone])}><a.icon className="size-4" aria-hidden /></span>
                        <span className="min-w-0 flex-1">
                          <span className="block truncate text-sm font-medium text-foreground">{a.label}</span>
                          <span className="block text-xs text-muted">{a.dest}</span>
                        </span>
                        <span className="tnum min-w-7 rounded-md bg-surface-3 px-2 py-0.5 text-center text-sm font-semibold">{data.attention[a.key]}</span>
                        <ChevronRight className="size-4 text-subtle transition-transform group-hover:translate-x-0.5" aria-hidden />
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </Card>
            <OtherQueues counts={data?.queues} error={isError} />
          </StaggerItem>

          <StaggerItem className="min-w-0 space-y-6 lg:col-span-2">
            <Card>
              <SectionHeader title="Application pipeline" description={`${pipelineTotal} application${pipelineTotal === 1 ? "" : "s"} in total`} />
              <dl className="mt-4 space-y-3.5">
                {PIPELINE.map(([l, k, tone]) => (
                  <div key={k} className="grid grid-cols-[minmax(0,8rem)_1fr_2.5rem] items-center gap-3 text-sm">
                    <dt className="truncate text-muted">{l}</dt>
                    <dd className="contents">
                      <AnimatedProgress value={data.pipeline[k] ?? 0} max={Math.max(1, pipelineTotal)} tone={tone} label={`${l}: ${data.pipeline[k] ?? 0} of ${pipelineTotal}`} />
                      <span className="tnum text-right font-semibold">{data.pipeline[k] ?? 0}</span>
                    </dd>
                  </div>
                ))}
              </dl>
            </Card>

            <Card>
              <SectionHeader title="Project staffing" description={data.staffing_gaps.length ? "Open projects with unfilled seats" : "Every open project is fully staffed."} />
              {data.staffing_gaps.length > 0 && (
                <ul className="mt-4 space-y-4">
                  {data.staffing_gaps.map((g) => (
                    <li key={g.id}>
                      <div className="mb-1.5 flex items-baseline justify-between gap-3 text-sm">
                        <Link className="min-w-0 truncate font-medium hover:text-primary hover:underline" href={`/ops/projects/${g.id}`}>{g.name}</Link>
                        <span className="tnum shrink-0 text-xs text-muted"><span className="font-semibold text-foreground">{g.assigned}</span>/{g.capacity} staffed · {g.capacity - g.assigned} open</span>
                      </div>
                      <AnimatedProgress size="sm" value={g.assigned} max={g.capacity} tone={g.assigned === 0 ? "warning" : "primary"} label={`${g.name}: ${g.assigned} of ${g.capacity} seats staffed`} />
                    </li>
                  ))}
                </ul>
              )}
            </Card>
          </StaggerItem>
        </div>
      </StaggerGroup>
    </>
  );
}
