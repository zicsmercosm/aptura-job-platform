"use client";
/**
 * Shared presentation for AI output: where it came from (live model, fixture or template), a genuine processing state
 * (elapsed time, never a made-up percentage), and the line between an AI suggestion and a person's decision.
 */
import { Bot, Cpu, FileText, FlaskConical, Sparkles, UserCheck } from "lucide-react";
import * as React from "react";
import { FadeIn, ProcessingDots } from "@/components/motion";
import { Badge } from "@/components/ui";
import { cn } from "@/lib/cn";

type Origin = "ai" | "fixture" | "template" | "rules" | "deterministic" | string | null | undefined;

/** Badge for where a piece of content came from. Live AI is "info"; anything not from a model says so plainly. */
export function AiOriginBadge({ origin, model, promptVersion, label, className }: { origin: Origin; model?: string | null; promptVersion?: string | null; label?: string; className?: string }) {
  if (origin === "ai") {
    return (
      <Badge tone="info" className={className}>
        <Sparkles className="size-3" aria-hidden />{label ?? "AI suggestion"}{model ? ` · ${model}` : ""}{promptVersion ? ` · ${promptVersion}` : ""}
      </Badge>
    );
  }
  if (origin === "deterministic" || origin === "rules") return <Badge className={className}><Cpu className="size-3" aria-hidden />{label ?? "Rule-based"}</Badge>;
  if (origin === "manual") return <Badge className={className}><UserCheck className="size-3" aria-hidden />{label ?? "Graded by a person"}</Badge>;
  if (origin === "template") return <Badge className={className}><FileText className="size-3" aria-hidden />{label ?? "Template draft (no AI)"}</Badge>;
  return <Badge tone="warning" className={className}><FlaskConical className="size-3" aria-hidden />{label ?? "Fixture (no model configured)"}</Badge>;
}

/** "A person decides" marker, for screens where an AI suggestion sits next to the human decision. */
export function HumanDecisionBadge({ decided, by, className }: { decided: boolean; by?: string | null; className?: string }) {
  return decided
    ? <Badge tone="success" className={className}><UserCheck className="size-3" aria-hidden />Decided by {by ?? "a reviewer"}</Badge>
    : <Badge className={className}><UserCheck className="size-3" aria-hidden />Awaiting a person&apos;s decision</Badge>;
}

function useElapsed(running: boolean) {
  const [s, setS] = React.useState(0);
  React.useEffect(() => {
    if (!running) return;
    const start = Date.now();
    setS(0);
    const t = window.setInterval(() => setS(Math.floor((Date.now() - start) / 1000)), 1000);
    return () => window.clearInterval(t);
  }, [running]);
  return s;
}

/**
 * Processing panel for a running AI request. Shows what is being produced and real elapsed time; after `slowAfter`
 * seconds it says the provider is slow, so a long wait never looks like a hang. Screen readers get a polite status.
 */
export function AiWorking({ title, detail, running = true, slowAfter = 25, className }: { title: string; detail?: React.ReactNode; running?: boolean; slowAfter?: number; className?: string }) {
  const s = useElapsed(running);
  if (!running) return null;
  return (
    <FadeIn y={4} className={cn("flex items-start gap-3 rounded-lg border border-info-border bg-info-soft p-3 text-sm", className)}>
      <span className="mt-0.5 grid size-7 shrink-0 place-items-center rounded-md bg-surface text-info shadow-xs"><Bot className="size-4" aria-hidden /></span>
      <div className="min-w-0 flex-1">
        {/* Announced once when processing starts, and once more if the provider is slow; the ticking seconds are not. */}
        <div role="status" aria-live="polite">
          <p className="flex items-center gap-2 font-medium text-foreground">{title}<ProcessingDots className="text-info" /></p>
          {detail && <div className="mt-0.5 text-muted">{detail}</div>}
          {s >= slowAfter && <p className="mt-1 text-xs text-muted">The AI provider is taking longer than usual; you can keep waiting, nothing will be sent twice.</p>}
        </div>
        <p className="tnum mt-1 text-xs text-muted" aria-hidden>{s}s elapsed</p>
      </div>
    </FadeIn>
  );
}
