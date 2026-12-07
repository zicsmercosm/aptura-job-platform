"use client";
import { ArrowRight, Award, CheckCircle2, FileText, FolderKanban, ListChecks } from "lucide-react";
import Link from "next/link";
import { AdditionalWork } from "@/components/additional-work";
import { AvailabilityCard, ProfileRefreshCard, StaffingOffers } from "@/components/availability";
import { EarningsCard } from "@/components/earnings-card";
import { AnimatedProgress, StaggerGroup, StaggerItem } from "@/components/motion";
import { Invitations, Recommendations } from "@/components/opportunities";
import { Badge, Card, LinkButton, LoadError, PageHeader, PageSkeleton, SectionHeader, StatusBadge } from "@/components/ui";
import { useMe } from "@/lib/auth";
import { useApplications, useMyProjects, useOnboarding, useProfile } from "@/lib/expert-queries";

type Action = { title: string; body: string; href: string; cta: string; urgent?: boolean };

export default function ExpertHome() {
  const { data: me } = useMe();
  const profile = useProfile();
  const apps = useApplications();
  const onb = useOnboarding();
  const projects = useMyProjects();
  if (profile.isLoading || apps.isLoading || onb.isLoading || projects.isLoading) return <PageSkeleton label="Loading your home page" />;
  if (!profile.data || !onb.data) return <><PageHeader title="Home" /><LoadError what="your home page" onRetry={() => { profile.refetch(); onb.refetch(); }} /></>;

  const actions: Action[] = [];
  const p = profile.data;
  if (!p.profile_confirmed_at) {
    actions.push(p.cv
      ? { title: "Confirm your profile", body: "Check what we extracted from your CV and confirm it.", href: "/expert/profile", cta: "Review profile", urgent: true }
      : { title: "Upload your CV", body: "We'll build your profile from it. You only do this once.", href: "/expert/profile", cta: "Upload CV", urgent: true });
  }
  for (const a of apps.data ?? []) {
    if (a.status !== "assessing") continue;
    const step = a.steps.find((s) => s.status === "pending");
    if (step) actions.push({ title: `Complete "${step.name}"`, body: `For ${a.job_title}. ${step.max_attempts - step.attempts_used} attempt(s) left.`, href: `/expert/applications/${a.id}`, cta: "Continue", urgent: true });
  }
  const o = onb.data;
  const sentOffer = o.offers.find((x) => x.status === "sent");
  if (sentOffer) actions.push({ title: "You have an offer", body: "Accept it to start onboarding.", href: "/expert/onboarding", cta: "Review offer", urgent: true });
  if (o.offer === "accepted" && ["none", "rejected", "expired"].includes(o.identity.status))
    actions.push({ title: "Verify your identity", body: o.identity.status === "rejected" ? `Your document was rejected: ${o.identity.reason}` : "Upload an ID document for review.", href: "/expert/onboarding", cta: "Upload ID", urgent: true });
  if (o.offer === "accepted" && o.msa.status !== "signed")
    actions.push({ title: "Sign the Master Services Agreement", body: "Required before you can be staffed on a project.", href: "/expert/onboarding", cta: "Read and sign", urgent: true });
  for (const m of projects.data ?? []) {
    if (m.status === "invited") actions.push({ title: `Invitation: ${m.project_name}`, body: `${m.terms?.currency} ${m.terms?.rate}/${m.terms?.rate_unit}. Review the terms.`, href: "/expert/projects", cta: "Review", urgent: true });
    if (m.status === "requirements_pending") actions.push({ title: `Project test for ${m.project_name}`, body: "Pass the project test to be assigned.", href: "/expert/projects", cta: "Take test", urgent: true });
  }
  const active = (projects.data ?? []).filter((m) => m.status === "assigned");
  const myApps = apps.data ?? [];
  // Passed assessment versions are reused by any later job or project that asks for the same version.
  const qualifications = Array.from(new Map(myApps.flatMap((a) => a.steps).filter((s) => s.status === "passed" || s.status === "satisfied").map((s) => [s.version_id, s])).values());
  const first = me?.full_name.split(" ")[0] ?? "";

  return (
    <StaggerGroup className="space-y-6">
      <StaggerItem>
        <PageHeader title={first ? `Hi ${first}` : "Home"}
          subtitle={actions.length ? `${actions.length} thing${actions.length === 1 ? "" : "s"} need${actions.length === 1 ? "s" : ""} your attention.` : "You're up to date. Here's your week and your work."} />
      </StaggerItem>

      <StaggerItem>
        <section aria-labelledby="todo">
          {actions.length === 0 ? (
            <Card className="flex items-center gap-3 py-4">
              <span className="grid size-8 place-items-center rounded-full bg-success-soft"><CheckCircle2 className="size-4 text-success" aria-hidden /></span>
              <p id="todo" className="text-sm">You&apos;re all caught up. <Link href="/expert/jobs" className="font-medium text-primary hover:underline">Browse open work</Link>.</p>
            </Card>
          ) : (
            <Card className="p-0">
              <div className="px-5 pt-5"><SectionHeader id="todo" icon={ListChecks} title="Next steps" description="Most urgent first." /></div>
              <ol className="mt-3 divide-y divide-border border-t border-border">
                {actions.map((a, i) => (
                  <li key={a.title} className="flex flex-wrap items-center gap-x-4 gap-y-2 px-5 py-3.5">
                    <span className="tnum grid size-6 shrink-0 place-items-center rounded-full bg-primary-soft text-xs font-semibold text-primary" aria-hidden>{i + 1}</span>
                    <div className="min-w-0 flex-1"><p className="font-medium">{a.title}</p><p className="text-sm text-muted">{a.body}</p></div>
                    <LinkButton href={a.href} size="sm">{a.cta} <ArrowRight aria-hidden /></LinkButton>
                  </li>
                ))}
              </ol>
            </Card>
          )}
        </section>
      </StaggerItem>

      {p.profile_confirmed_at && (
        <StaggerItem className="space-y-4">
          <StaffingOffers />
          {/* Side by side on desktop, stacked on mobile; requests show even before availability is submitted. */}
          <div className="grid items-start gap-4 lg:grid-cols-2 [&>*]:min-w-0">
            <AvailabilityCard />
            <AdditionalWork />
          </div>
          <ProfileRefreshCard />
          <Invitations />
        </StaggerItem>
      )}

      <StaggerItem className="grid gap-4 md:grid-cols-2 [&>*]:min-w-0">
        <Card>
          <SectionHeader icon={FolderKanban} title="Active projects" description={active.length ? "Open a project for its hub, resources and policies." : undefined} />
          {active.length === 0 ? <p className="mt-3 text-sm text-muted">None yet. Projects appear here once ops assign you.</p> : (
            <ul className="mt-3 divide-y divide-border text-sm">{active.map((m) => (
              <li key={m.id} className="flex items-center justify-between gap-3 py-2.5 first:pt-0 last:pb-0">
                <Link className="min-w-0 truncate font-medium hover:text-primary hover:underline" href={`/expert/projects/${m.project_id}`}>{m.project_name}</Link>
                <StatusBadge status={m.status} />
              </li>
            ))}</ul>
          )}
        </Card>
        <Card>
          <SectionHeader icon={FileText} title="Applications" action={myApps.length > 5 ? <Link className="text-[13px] font-medium text-primary hover:underline" href="/expert/applications">All applications</Link> : undefined} />
          {myApps.length === 0 ? <p className="mt-3 text-sm text-muted">No applications yet. <Link className="font-medium text-primary hover:underline" href="/expert/jobs">Find work</Link> to apply.</p> : (
            <ul className="mt-3 space-y-3 text-sm">{myApps.slice(0, 5).map((a) => {
              const done = a.steps.filter((s) => s.status === "passed" || s.status === "satisfied").length;
              return (
                <li key={a.id}>
                  <div className="flex items-center justify-between gap-2"><Link className="min-w-0 truncate font-medium hover:text-primary hover:underline" href={`/expert/applications/${a.id}`}>{a.job_title}</Link><StatusBadge status={a.status} /></div>
                  {a.steps.length > 0 && <div className="mt-1.5 flex items-center gap-2">
                    <AnimatedProgress size="sm" value={done} max={a.steps.length} tone={a.status === "rejected" ? "muted" : "success"} label={`${a.job_title}: ${done} of ${a.steps.length} assessment steps passed`} />
                    <span className="tnum shrink-0 text-xs text-muted">{done}/{a.steps.length} steps</span>
                  </div>}
                </li>
              );
            })}</ul>
          )}
        </Card>
        <EarningsCard />
        {qualifications.length > 0 && (
          <Card className="md:col-span-2">
            <SectionHeader icon={Award} title="Your qualifications" description="Passed assessments carry over to any job or project that uses the same version, so you won't retake them." />
            <ul className="mt-3 flex flex-wrap gap-2">{qualifications.map((s) => (
              <li key={s.version_id}><Badge tone="success" dot>{s.name}</Badge></li>
            ))}</ul>
          </Card>
        )}
      </StaggerItem>

      {p.profile_confirmed_at && <StaggerItem><Recommendations /></StaggerItem>}
    </StaggerGroup>
  );
}
