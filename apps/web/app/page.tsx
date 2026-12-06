"use client";
import { JobsBrowser } from "@/components/jobs-browser";
import { PublicHeader } from "@/components/public-header";

export default function Home() {
  return (
    <>
      <PublicHeader />
      <main className="mx-auto max-w-5xl px-4 py-10">
        <h1 className="text-3xl font-semibold tracking-tight">Expert work, matched to what you know</h1>
        <p className="mt-2 max-w-2xl text-muted">
          Apply once with your CV. Passed assessments, identity checks and agreements carry over to every future project.
        </p>
        <div className="mt-8"><JobsBrowser hrefFor={(j) => `/jobs/${j.id}`} /></div>
      </main>
    </>
  );
}
