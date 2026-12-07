"use client";
import { CalendarClock, ChevronDown, ListChecks, Target, Wrench } from "lucide-react";
import { useState } from "react";
import { Reveal } from "@/components/motion";
import { Badge, Card } from "@/components/ui";
import { date } from "@/lib/format";
import type { ProposalForm } from "@/lib/proposals";

/** Ops-approved guidance for a proposal form. Shown next to every step of the form, never generated per candidate. */
export function ProposalGuidance({ form, compact }: { form: ProposalForm; compact?: boolean }) {
  const g = form.guidance ?? {};
  const tools = form.permitted_tools;
  const [openEx, setOpenEx] = useState<number | null>(null);
  const empty = !g.purpose && !g.deliverables?.length && !g.submission_requirements?.length && !g.examples?.length && !tools?.text && !g.deadline;
  if (empty && !tools?.ai_writing_prohibited) return null;
  return (
    <Card className="space-y-4 text-sm" data-testid="proposal-guidance">
      {!compact && <p className="text-xs font-semibold uppercase tracking-wide text-muted">Guidance</p>}
      {g.purpose && <div className="flex gap-2"><Target className="mt-0.5 size-4 shrink-0 text-primary" aria-hidden /><p className="leading-relaxed">{g.purpose}</p></div>}
      {g.deadline && (
        <p className="flex items-center gap-2"><CalendarClock className="size-4 text-muted" aria-hidden />Deadline {date(g.deadline)}
          {form.deadline_passed && <Badge tone="danger">Closed</Badge>}</p>
      )}
      {!!g.deliverables?.length && <div><p className="mb-1 font-medium">What to deliver</p><ul className="list-disc space-y-0.5 pl-5">{g.deliverables.map((d) => <li key={d}>{d}</li>)}</ul></div>}
      {!!g.submission_requirements?.length && (
        <div><p className="mb-1 flex items-center gap-1.5 font-medium"><ListChecks className="size-4" aria-hidden />Submission requirements</p>
          <ul className="list-disc space-y-0.5 pl-5">{g.submission_requirements.map((d) => <li key={d}>{d}</li>)}</ul></div>
      )}
      {(tools?.text || tools?.ai_writing_prohibited) && (
        <div><p className="mb-1 flex items-center gap-1.5 font-medium"><Wrench className="size-4" aria-hidden />Permitted tools</p>
          {tools.text && <p>{tools.text}</p>}
          {tools.ai_writing_prohibited && <p className="mt-1 text-warning">This project doesn&apos;t allow AI-written work.</p>}
        </div>
      )}
      {!!g.examples?.length && !compact && (
        <div className="space-y-1.5">
          <p className="font-medium">Approved examples</p>
          {g.examples.map((ex, i) => (
            <div key={ex.title} className="rounded-lg border border-border">
              <button type="button" aria-expanded={openEx === i} onClick={() => setOpenEx(openEx === i ? null : i)}
                className="flex w-full items-center justify-between gap-2 px-3 py-2 text-left font-medium hover:bg-surface-2">
                {ex.title}<ChevronDown className={`size-4 transition-transform ${openEx === i ? "rotate-180" : ""}`} aria-hidden />
              </button>
              <Reveal show={openEx === i}><p className="whitespace-pre-line px-3 pb-3 text-muted">{ex.body}</p></Reveal>
            </div>
          ))}
          <p className="text-xs text-muted">General examples approved by the project team. Don&apos;t copy them: your proposal must be your own.</p>
        </div>
      )}
    </Card>
  );
}
