"use client";
import { useQuery } from "@tanstack/react-query";
import { Search } from "lucide-react";
import { useState } from "react";
import { JobCard } from "@/components/job-card";
import { Empty, ErrorBox, Input, Select, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Job } from "@/lib/types";

export function JobsBrowser({ hrefFor }: { hrefFor: (j: Job) => string }) {
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  const { data, isLoading, error } = useQuery({
    queryKey: ["jobs", q, type],
    queryFn: () => api<Job[]>(`/jobs?${new URLSearchParams({ ...(q && { q }), ...(type && { job_type: type }) })}`),
  });
  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-3 size-4 text-muted" />
          <Input aria-label="Search jobs" className="pl-9" placeholder="Search by title, skill or domain" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select aria-label="Job type" className="sm:w-48" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All opportunities</option>
          <option value="project">Project roles</option>
          <option value="evergreen">Talent pools</option>
        </Select>
      </div>
      <ErrorBox error={error} />
      {isLoading ? <Spinner /> : data?.length ? (
        <div className="space-y-3">{data.map((j) => <JobCard key={j.id} job={j} href={hrefFor(j)} />)}</div>
      ) : <Empty title="No open jobs match">Try a different search.</Empty>}
    </div>
  );
}
