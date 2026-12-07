"use client";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useState } from "react";
import { JobCard } from "@/components/job-card";
import { Button, Empty, ErrorBox, Input, Select, Skeleton } from "@/components/ui";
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
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-subtle" aria-hidden />
          <Input aria-label="Search jobs" type="search" className="h-10 pl-9" placeholder="Search by title, skill or domain" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <Select aria-label="Job type" className="h-10 sm:w-52" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All opportunities</option>
          <option value="project">Project roles</option>
          <option value="evergreen">Talent pools</option>
        </Select>
      </div>
      <ErrorBox error={error} />
      {data && <p className="tnum text-xs text-muted" role="status">{data.length} opportunit{data.length === 1 ? "y" : "ies"}{q || type ? " match your filters" : " open"}</p>}
      {isLoading ? <div className="space-y-3" role="status" aria-label="Loading jobs">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-32 rounded-xl" />)}</div> : data?.length ? (
        <div className="space-y-3">{data.map((j) => <JobCard key={j.id} job={j} href={hrefFor(j)} />)}</div>
      ) : <Empty title="No open jobs match" icon={Search} action={(q || type) && <Button variant="secondary" size="sm" onClick={() => { setQ(""); setType(""); }}><X aria-hidden />Clear filters</Button>}>Try a different search.</Empty>}
    </div>
  );
}
