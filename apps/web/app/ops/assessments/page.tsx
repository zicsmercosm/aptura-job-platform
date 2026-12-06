"use client";
import Link from "next/link";
import { Badge, Card, Empty, LinkButton, PageHeader, Spinner } from "@/components/ui";
import { useAssessments } from "@/lib/ops-queries";

export default function Library() {
  const { data, isLoading } = useAssessments();
  return (
    <>
      <PageHeader title="Assessment library" subtitle="Reusable across jobs and projects. Versions are immutable, so a pass is always tied to exactly what was asked." actions={<div className="flex gap-2"><LinkButton href="/ops/assessments/generate">Generate with AI</LinkButton><LinkButton variant="secondary" href="/ops/assessments/new">New assessment</LinkButton></div>} />
      {isLoading ? <Spinner /> : !data?.length ? <Empty title="No assessments yet" action={<LinkButton href="/ops/assessments/new">Create one</LinkButton>} /> : (
        <div className="grid gap-4 md:grid-cols-2">
          {data.map((a) => (
            <Card key={a.id} className="space-y-2">
              <div className="flex items-start justify-between gap-2"><Link href={`/ops/assessments/${a.id}`} className="font-semibold hover:text-primary">{a.name}</Link><Badge tone={a.kind === "quiz" ? "info" : "warning"}>{a.kind === "quiz" ? "Auto-marked quiz" : a.kind === "written" ? "Written" : a.kind === "practical" ? "Practical" : "Mixed"}</Badge></div>
              {a.versions?.some((v) => v.status === "draft") && <Badge tone="warning">Draft awaiting approval</Badge>}
              {a.description && <p className="text-sm text-muted">{a.description}</p>}
              {a.latest && <p className="text-sm">v{a.latest.version} · {a.latest.question_count} questions · pass {a.latest.passing_score}% · {a.latest.max_attempts} attempt{a.latest.max_attempts > 1 ? "s" : ""} · valid {a.latest.validity_days} days{a.latest.time_limit_minutes && ` · ${a.latest.time_limit_minutes} min`}{!a.latest.auto_decide && " · manual decision"}</p>}
              <div className="flex flex-wrap gap-1.5">{a.skill_tags.map((t) => <Badge key={t}>{t}</Badge>)}</div>
            </Card>
          ))}
        </div>
      )}
    </>
  );
}
