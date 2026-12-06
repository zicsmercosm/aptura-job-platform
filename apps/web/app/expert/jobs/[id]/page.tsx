"use client";
import { use } from "react";
import { JobDetail } from "@/components/job-detail";

export default function ExpertJob({ params }: { params: Promise<{ id: string }> }) {
  return <JobDetail id={use(params).id} inPortal />;
}
