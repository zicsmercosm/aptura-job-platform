"use client";
import { Badge } from "@/components/ui";
import type { Profile } from "@/lib/types";

/** Parsed profile plus CV analysis, as ops sees it. Every AI-derived item shows its source and evidence. */
export function ProfileSummary({ p }: { p: Profile }) {
  const a = p.extraction?.analysis;
  return (
    <div className="space-y-4 text-sm">
      <div>
        <p className="font-medium">{p.headline ?? "No headline"}</p>
        <p className="text-muted">{[p.country, p.years_experience != null ? `${p.years_experience} yrs experience` : null, p.weekly_availability_hours ? `${p.weekly_availability_hours} h/week` : null].filter(Boolean).join(" · ")}</p>
        {p.summary && <p className="mt-2">{p.summary}</p>}
      </div>
      <Section title="Skills">
        <div className="flex flex-wrap gap-1.5">{p.skills.map((s) => <Badge key={s.name} tone="info"><span title={s.evidence ?? "Entered by expert"}>{s.name}</span></Badge>)}</div>
      </Section>
      {p.domains.length > 0 && <Section title="Domains"><div className="flex flex-wrap gap-1.5">{p.domains.map((d) => <Badge key={d.name}>{d.name}</Badge>)}</div></Section>}
      {p.employment.length > 0 && (
        <Section title="Experience">
          <ul className="space-y-1">{p.employment.map((e, i) => <li key={i}><span className="font-medium">{e.title}</span>{e.organisation && `, ${e.organisation}`} <span className="text-muted">{[e.start, e.end].filter(Boolean).join(" – ")}</span></li>)}</ul>
        </Section>
      )}
      {p.education.length > 0 && <Section title="Education"><ul>{p.education.map((e, i) => <li key={i}>{e.degree}{e.institution && `, ${e.institution}`} {e.year && <span className="text-muted">({e.year})</span>}</li>)}</ul></Section>}
      <Section title="CV analysis">
        {!p.extraction ? <p className="text-muted">No CV processed yet.</p> : (
          <div className="space-y-2 rounded-lg border border-border bg-surface-2/50 p-3">
            <p className="text-xs text-muted">Source: {p.extraction.source_label}{p.extraction.model_id && ` · ${p.extraction.model_id}`}</p>
            {!a ? <p className="text-muted">No AI analysis for this CV. Review the document directly.</p> : (
              <>
                <p>Seniority: <span className="font-medium capitalize">{a.seniority}</span></p>
                {a.strengths?.length > 0 && <List label="Strengths" items={a.strengths} />}
                {a.gaps?.length > 0 && <List label="Information to confirm" items={a.gaps} />}
                {a.best_fit_domains?.length > 0 && <List label="Best-fit domains" items={a.best_fit_domains} />}
                {a.flags?.length > 0 && <List label="Flags to check" items={a.flags.map((f: { kind: string; detail: string }) => `${f.kind.replaceAll("_", " ")}: ${f.detail}`)} warn />}
              </>
            )}
          </div>
        )}
      </Section>
      {p.cv && <a className="text-primary hover:underline" href={`/api/v1/documents/${p.cv.id}/download`} target="_blank" rel="noreferrer">Open CV ({p.cv.filename})</a>}
    </div>
  );
}

function Section({ title, children }: { title: string; children: React.ReactNode }) {
  return <div><h4 className="mb-1.5 text-xs font-semibold uppercase tracking-wide text-muted">{title}</h4>{children}</div>;
}

function List({ label, items, warn }: { label: string; items: string[]; warn?: boolean }) {
  return <div><p className={warn ? "font-medium text-warning" : "font-medium"}>{label}</p><ul className="ml-4 list-disc">{items.map((x, i) => <li key={i}>{x}</li>)}</ul></div>;
}
