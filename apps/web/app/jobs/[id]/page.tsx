"use client";
import { use } from "react";
import { JobDetail } from "@/components/job-detail";
import { PublicHeader } from "@/components/public-header";

export default function PublicJob({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  return (
    <>
      <PublicHeader />
      <main className="mx-auto max-w-5xl px-4 py-8"><JobDetail id={id} /></main>
    </>
  );
}
