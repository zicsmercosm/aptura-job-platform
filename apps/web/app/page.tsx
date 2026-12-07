"use client";
import { ArrowRight, BadgeCheck, ClipboardCheck, FileUp, FolderKanban } from "lucide-react";
import { JobsBrowser } from "@/components/jobs-browser";
import { FadeIn, StaggerGroup, StaggerItem } from "@/components/motion";
import { PublicHeader } from "@/components/public-header";
import { buttonClass, LinkButton } from "@/components/ui";

const JOURNEY = [
  { icon: FileUp, title: "Apply", body: "Upload your CV once. We draft a profile from it, and you check and confirm every detail." },
  { icon: ClipboardCheck, title: "Qualify", body: "Take the assessments a role asks for. A pass carries over to other roles that use the same assessment." },
  { icon: BadgeCheck, title: "Onboard", body: "Accept an offer, verify your identity and sign the agreement. You do this once, not per project." },
  { icon: FolderKanban, title: "Join projects", body: "Ops invite you to projects that fit your skills and the weekly hours you confirm." },
];

export default function Home() {
  return (
    <>
      <PublicHeader />
      <main>
        <section className="border-b border-border">
          <div className="mx-auto max-w-6xl px-4 pb-14 pt-14 sm:px-6 sm:pt-20">
            <FadeIn className="max-w-3xl">
              <p className="mb-3 text-[13px] font-medium text-primary">Aptura expert network</p>
              <h1 className="text-[32px] font-semibold leading-[1.1] tracking-[-0.025em] sm:text-5xl">Expert work, matched to what you know</h1>
              <p className="mt-4 max-w-2xl text-base leading-relaxed text-muted sm:text-lg">
                Apply once with your CV. Passed assessments, identity checks and agreements carry over to every future project.
              </p>
              <div className="mt-7 flex flex-wrap gap-3">
                <LinkButton href="/register" size="lg">Create your profile <ArrowRight aria-hidden /></LinkButton>
                <a href="#open-work" className={buttonClass("secondary", "lg")}>Browse open work</a>
              </div>
            </FadeIn>
            <StaggerGroup as="section" aria-label="How it works" className="mt-14 grid gap-px overflow-hidden rounded-xl border border-border bg-border sm:grid-cols-2 lg:grid-cols-4">
              {JOURNEY.map((s, i) => (
                <StaggerItem key={s.title} className="bg-surface p-5">
                  <div className="flex items-center gap-2.5">
                    <span className="grid size-8 place-items-center rounded-lg bg-primary-soft text-primary"><s.icon className="size-4" aria-hidden /></span>
                    <span className="tnum text-xs font-medium text-subtle">Step {i + 1}</span>
                  </div>
                  <h2 className="mt-3 text-[15px] font-semibold">{s.title}</h2>
                  <p className="mt-1 text-sm leading-relaxed text-muted">{s.body}</p>
                </StaggerItem>
              ))}
            </StaggerGroup>
            <p className="mt-3 text-xs text-muted">Applications that complete the required assessments are reviewed by a person; an application closes automatically if its assessment attempts run out without a pass. Applying or passing doesn&apos;t guarantee an offer or a set amount of work.</p>
          </div>
        </section>
        <section id="open-work" className="mx-auto max-w-6xl scroll-mt-16 px-4 py-12 sm:px-6" aria-labelledby="open-work-h">
          <h2 id="open-work-h" className="text-xl font-semibold tracking-tight">Open work</h2>
          <p className="mb-6 mt-1 text-sm text-muted">Project roles have a defined scope. Talent pools keep you on file for future projects in that area.</p>
          <JobsBrowser hrefFor={(j) => `/jobs/${j.id}`} />
        </section>
      </main>
      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-wrap justify-between gap-2 px-4 py-6 text-xs text-muted sm:px-6">
          <span>Aptura · expert sourcing work-trial build</span>
          <span>Privacy notice and AI-use disclosure are shown when you create a profile.</span>
        </div>
      </footer>
    </>
  );
}
