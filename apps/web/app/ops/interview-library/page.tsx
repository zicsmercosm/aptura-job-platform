"use client";
import { useQuery } from "@tanstack/react-query";
import { Plus } from "lucide-react";
import Link from "next/link";
import { StaggerGroup, StaggerItem } from "@/components/motion";
import { Badge, Card, Empty, ErrorBox, LinkButton, PageHeader, PageSkeleton } from "@/components/ui";
import { api } from "@/lib/api";
import type { LibraryRow } from "@/lib/interviews";

export default function InterviewLibrary() {
  const q = useQuery({ queryKey: ["interview-library"], queryFn: () => api<LibraryRow[]>("/ops/interview-library") });
  if (q.isLoading) return <PageSkeleton label="Loading interview library" rows={3} />;
  return (
    <>
      <PageHeader title="Interview library" subtitle="Versioned interviews. Published versions never change; editing creates a new draft. A person decides every outcome."
        actions={<LinkButton href="/ops/interview-library/new"><Plus className="size-4" aria-hidden />New interview</LinkButton>} />
      <ErrorBox error={q.error} />
      {!q.data?.length ? <Empty title="No interviews yet">Create one, or draft it with AI and review it.</Empty> : (
        <StaggerGroup className="grid gap-3 lg:grid-cols-2">
          {q.data.map((d) => (
            <StaggerItem key={d.id}>
              <Link href={`/ops/interview-library/${d.id}`} className="block h-full">
                <Card className="h-full space-y-2 transition-colors hover:border-primary/50" data-testid="library-row">
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <p className="font-semibold">{d.name}</p>
                    <span className="flex gap-1.5">
                      <Badge tone={d.visibility === "catalogue" ? "info" : "neutral"}>{d.visibility === "catalogue" ? "Catalogue" : "Invitation only"}</Badge>
                      {d.latest_published_version ? <Badge tone="success">v{d.latest_published_version} published</Badge> : <Badge tone="warning">Not published</Badge>}
                      {d.has_draft && <Badge>Draft</Badge>}
                    </span>
                  </div>
                  {d.description && <p className="text-sm text-muted">{d.description}</p>}
                  {d.competencies.length > 0 && <p className="flex flex-wrap gap-1">{d.competencies.map((c) => <Badge key={c}>{c}</Badge>)}</p>}
                  {d.latest && <p className="text-xs text-muted">{d.latest.questions.length} question{d.latest.questions.length === 1 ? "" : "s"}{d.latest.duration_minutes ? ` · ${d.latest.duration_minutes} min` : " · untimed"} · {d.latest.max_attempts} attempt{d.latest.max_attempts === 1 ? "" : "s"} · valid {d.latest.validity_days} days{d.latest.adaptive ? " · adaptive" : ""}</p>}
                </Card>
              </Link>
            </StaggerItem>
          ))}
        </StaggerGroup>
      )}
    </>
  );
}
