"use client";
import { JobsBrowser } from "@/components/jobs-browser";
import { PageHeader } from "@/components/ui";

export default function ExpertJobs() {
  return (
    <>
      <PageHeader title="Find work" subtitle="Steps you've already passed carry over automatically." />
      <JobsBrowser hrefFor={(j) => `/expert/jobs/${j.id}`} />
    </>
  );
}
