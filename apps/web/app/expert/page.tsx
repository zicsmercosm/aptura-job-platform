"use client";
import { ArrowRight, CheckCircle2 } from "lucide-react";
import Link from "next/link";
import { Invitations, Recommendations } from "@/components/opportunities";
import { EarningsCard } from "@/components/earnings-card";
import { AvailabilityCard, ProfileRefreshCard, StaffingOffers } from "@/components/availability";
import { Card, LinkButton, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { useMe } from "@/lib/auth";
import { useApplications, useMyProjects, useOnboarding, useProfile } from "@/lib/expert-queries";

type Action = { title: string; body: string; href: string; cta: string; urgent?: boolean };

export default function ExpertHome() {
  const { data: me } = useMe();
  const profile = useProfile();
  const apps = useApplications();
  const onb = useOnboarding();
  const projects = useMyProjects();
  if (profile.isLoading || apps.isLoading || onb.isLoading || projects.isLoading) return <Spinner />;

  const actions: Action[] = [];
  const p = profile.data!;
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
  const o = onb.data!;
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

  return (
    <div className="space-y-8">
      <PageHeader title={`Hi ${me?.full_name.split(" ")[0] ?? ""}`} subtitle="Here's what needs your attention." />
      {p.profile_confirmed_at && <div className="space-y-3"><AvailabilityCard /><StaffingOffers /><ProfileRefreshCard /><Invitations /><Recommendations /></div>}
      <section aria-labelledby="todo">
        <h2 id="todo" className="mb-3 text-sm font-semibold uppercase tracking-wide text-muted">Next steps</h2>
        {actions.length === 0 ? (
          <Card className="flex items-center gap-3"><CheckCircle2 className="size-5 text-success" /><p className="text-sm">You&apos;re all caught up. <Link href="/expert/jobs" className="text-primary">Browse open work</Link>.</p></Card>
        ) : (
          <div className="space-y-3">
            {actions.map((a) => (
              <Card key={a.title} className="flex flex-wrap items-center justify-between gap-3 border-l-4 border-l-primary">
                <div><p className="font-medium">{a.title}</p><p className="text-sm text-muted">{a.body}</p></div>
                <LinkButton href={a.href} size="sm">{a.cta} <ArrowRight className="size-4" /></LinkButton>
              </Card>
            ))}
          </div>
        )}
      </section>
      <div className="grid gap-4 md:grid-cols-2">
        <EarningsCard />
        <Card>
          <h2 className="font-semibold">Active projects</h2>
          {active.length === 0 ? <p className="mt-2 text-sm text-muted">None yet.</p> : (
            <ul className="mt-3 space-y-2 text-sm">{active.map((m) => <li key={m.id} className="flex justify-between"><span>{m.project_name}</span><StatusBadge status={m.status} /></li>)}</ul>
          )}
        </Card>
        <Card>
          <h2 className="font-semibold">Applications</h2>
          {(apps.data ?? []).length === 0 ? <p className="mt-2 text-sm text-muted">No applications yet.</p> : (
            <ul className="mt-3 space-y-2 text-sm">{apps.data!.slice(0, 5).map((a) => (
              <li key={a.id} className="flex justify-between gap-2"><Link className="truncate hover:text-primary" href={`/expert/applications/${a.id}`}>{a.job_title}</Link><StatusBadge status={a.status} /></li>
            ))}</ul>
          )}
        </Card>
      </div>
    </div>
  );
}
