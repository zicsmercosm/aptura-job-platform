"use client";
import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { Badge, Select } from "@/components/ui";
import { api } from "@/lib/api";
import type { LibraryRow } from "@/lib/interviews";

/** Multi-select of published interview versions for a job or project. Experts who passed the exact version reuse it. */
export function InterviewPicker({ value, onChange }: { value: string[]; onChange: (v: string[]) => void }) {
  const { data } = useQuery({ queryKey: ["interview-library"], queryFn: () => api<LibraryRow[]>("/ops/interview-library") });
  const rows = (data ?? []).filter((d) => d.versions.some((v) => v.status === "published"));
  if (!rows.length) return <p className="text-sm text-muted">No published interviews yet. <Link className="text-primary" href="/ops/interview-library">Open the interview library</Link>.</p>;
  return (
    <div className="space-y-2" data-testid="interview-picker">
      {rows.map((d) => {
        const published = d.versions.filter((v) => v.status === "published").sort((a, b) => b.version - a.version);
        const chosen = published.find((v) => value.includes(v.id));
        const toggle = () => onChange(chosen ? value.filter((x) => x !== chosen.id) : [...value, published[0].id]);
        return (
          <div key={d.id} className="flex flex-wrap items-center gap-3 rounded-lg border border-border p-3 hover:bg-surface-2">
            <label className="flex flex-1 cursor-pointer items-start gap-3 text-sm">
              <input type="checkbox" className="mt-1" checked={!!chosen} onChange={toggle} />
              <span><span className="font-medium">{d.name}</span> <Badge tone={d.visibility === "catalogue" ? "info" : "neutral"}>{d.visibility === "catalogue" ? "Catalogue" : "Invitation only"}</Badge>
                {d.latest && <span className="text-muted"> · {d.latest.questions.length} questions{d.latest.duration_minutes ? ` · ${d.latest.duration_minutes} min` : ""}</span>}
                {chosen && chosen.id !== published[0].id && <span className="ml-1 text-xs text-warning">A newer version (v{published[0].version}) is published</span>}
              </span>
            </label>
            {chosen && published.length > 1 && (
              <Select aria-label={`${d.name} version`} className="w-28" value={chosen.id} onChange={(e) => onChange(value.map((x) => (x === chosen.id ? e.target.value : x)))}>
                {published.map((v) => <option key={v.id} value={v.id}>v{v.version}</option>)}
              </Select>
            )}
          </div>
        );
      })}
      <p className="text-xs text-muted">Each job keeps the exact version chosen here. Once people have applied, interviews change only through the library's audited "Use on jobs and projects" step, which never rejects anyone automatically.</p>
    </div>
  );
}
