"use client";
import Link from "next/link";
import { Badge } from "@/components/ui";
import { useAssessments } from "@/lib/ops-queries";

export function AssessmentPicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const { data } = useAssessments();
  if (!data?.length) return <p className="text-sm text-muted">No assessments yet. <Link className="text-primary" href="/ops/assessments/new">Create one</Link>.</p>;
  return (
    <div className="space-y-2">
      {data.filter((a) => a.latest).map((a) => {
        const vid = a.latest!.id;
        const on = value.includes(vid);
        return (
          <label key={a.id} className="flex cursor-pointer items-start gap-3 rounded-lg border border-border p-3 hover:bg-surface-2">
            <input type="checkbox" className="mt-1" checked={on} onChange={() => onChange(on ? value.filter((x) => x !== vid) : [...value, vid])} />
            <span className="text-sm">
              <span className="font-medium">{a.name}</span> <Badge>{a.kind}</Badge> <span className="text-muted">v{a.latest!.version} · {a.latest!.question_count} questions · pass {a.latest!.passing_score}% · {a.latest!.max_attempts} attempt{a.latest!.max_attempts === 1 ? "" : "s"}</span>
              {on && <span className="ml-2 text-xs text-primary">Step {value.indexOf(vid) + 1}</span>}
            </span>
          </label>
        );
      })}
    </div>
  );
}
