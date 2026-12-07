"use client";
import { useQuery } from "@tanstack/react-query";
import { Search, X } from "lucide-react";
import { useEffect, useState } from "react";
import { JobCard } from "@/components/job-card";
import { Button, Empty, ErrorBox, Input, Select, Skeleton } from "@/components/ui";
import { api } from "@/lib/api";
import type { Job } from "@/lib/types";

type Terms = { tokens: string[]; groups: string[][]; corrections: Record<string, string> };

export function JobsBrowser({ hrefFor }: { hrefFor: (j: Job) => string }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  const [type, setType] = useState("");
  // Search after typing pauses, not on every keystroke.
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 300); return () => clearTimeout(t); }, [text]);
  const { data, isLoading, isFetching, error } = useQuery({
    queryKey: ["jobs", q, type],
    queryFn: () => api<Job[]>(`/jobs?${new URLSearchParams({ ...(q && { q }), ...(type && { job_type: type }) })}`),
    placeholderData: (prev) => prev,
  });
  const terms = useQuery({ queryKey: ["job-search-terms", q, type], enabled: q.length >= 2,
    queryFn: () => api<Terms>(`/jobs/search-terms?${new URLSearchParams({ q, ...(type && { job_type: type }) })}`) });
  const fixes = Object.entries(terms.data?.corrections ?? {});
  const extra = (terms.data?.groups ?? []).flat().filter((t) => !(terms.data?.tokens ?? []).includes(t) && !Object.values(terms.data?.corrections ?? {}).includes(t));
  return (
    <div className="space-y-4">
      <div className="flex flex-col gap-2 sm:flex-row">
        <div className="relative flex-1">
          <Search className="pointer-events-none absolute left-3 top-1/2 size-4 -translate-y-1/2 text-subtle" aria-hidden />
          <Input aria-label="Search jobs" type="search" className="h-10 pl-9" placeholder="Search by title, skill or domain" value={text} onChange={(e) => setText(e.target.value)} />
        </div>
        <Select aria-label="Job type" className="h-10 sm:w-52" value={type} onChange={(e) => setType(e.target.value)}>
          <option value="">All opportunities</option>
          <option value="project">Project roles</option>
          <option value="evergreen">Talent pools</option>
        </Select>
      </div>
      <ErrorBox error={error} />
      {data && (
        <div className="space-y-0.5 text-xs text-muted" role="status">
          <p className="tnum">{data.length} opportunit{data.length === 1 ? "y" : "ies"}{q || type ? " match your filters" : " open"}{isFetching ? " · updating…" : ""}</p>
          {q && fixes.length > 0 && <p>Showing results for {fixes.map(([from, to], i) => <span key={from}>{i > 0 && ", "}<strong className="text-foreground">{to}</strong> (you typed “{from}”)</span>)}</p>}
          {q && extra.length > 0 && <p>Also matching related terms: {extra.slice(0, 6).join(", ")}</p>}
        </div>
      )}
      {isLoading ? <div className="space-y-3" role="status" aria-label="Loading jobs">{[0, 1, 2].map((i) => <Skeleton key={i} className="h-32 rounded-xl" />)}</div> : data?.length ? (
        <div className="space-y-3">{data.map((j) => <JobCard key={j.id} job={j} href={hrefFor(j)} />)}</div>
      ) : <Empty title="No open jobs match" icon={Search} action={(q || type) && <Button variant="secondary" size="sm" onClick={() => { setText(""); setQ(""); setType(""); }}><X aria-hidden />Clear filters</Button>}>Try a different search.</Empty>}
    </div>
  );
}
