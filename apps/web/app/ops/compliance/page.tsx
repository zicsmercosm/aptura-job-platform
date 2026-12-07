"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { Suspense, useState } from "react";
import { AiOriginBadge, AiWorking } from "@/components/ai";
import { ComplianceWorkspace, ReviewQueue, type RequestPrefill } from "@/components/compliance-workspace";
import { NeedsProject, useProjectScope } from "@/components/project-scope";
import { Badge, Button, Callout, Card, ErrorBox, FindingList, PageHeader, SectionHeader, Select, Spinner, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";
import { SubjectPicker, type Subject } from "@/components/subject-picker";

type Platform = { id: string; version: string; title: string; text: string; declaration: string | null };
type Policies = { levels: string[]; outcomes: string[]; platform: Platform[] };
type Integration = { provider: string; enabled: boolean; note: string };
type Answer = { provider: string; model: string | null; answer: string; cited_policy_ids: string[]; suggestions: string[]; note: string;
  links?: { label: string; href: string }[]; escalation?: string;
  binding_findings: { code: string; policy_id: string; policy_version: string; severity: string; field: string | null; explanation: string; resolution: string }[] };

const SUBJECTS = [["", "No specific item"], ["project", "Project"], ["assessment_version", "Assessment version"], ["proposal_form", "Proposal form"],
  ["attempt", "Assessment attempt"], ["proposal", "Proposal"]] as const;

function PlatformPolicy({ p }: { p: Platform }) {
  return (
    <div className="rounded-lg border border-border p-3 text-sm">
      <p className="font-medium">{p.title} <Badge>{p.id} v{p.version}</Badge></p>
      <p className="mt-1">{p.text}</p>
      {p.declaration && <p className="mt-1 text-xs text-muted">Declaration at submission: “{p.declaration}”</p>}
    </div>
  );
}

export default function CompliancePage() {
  return <Suspense><Compliance /></Suspense>;
}

function Compliance() {
  // Other pages link here with the item preselected (?subject_type=…&subject_id=…&label=…).
  const params = useSearchParams();
  const pre = params.get("subject_type") && params.get("subject_id") ? { type: params.get("subject_type")!, id: params.get("subject_id")!, label: params.get("label") ?? "Selected item" } : null;
  const pol = useQuery({ queryKey: ["policies"], queryFn: () => api<Policies>("/compliance/policies") });
  const integ = useQuery({ queryKey: ["integrations"], queryFn: () => api<Integration[]>("/ops/integrations") });
  const { has, projectId, projectName } = useProjectScope();
  const [prefill, setPrefill] = useState<RequestPrefill>(null);
  const [message, setMessage] = useState("");
  const [subjectType, setSubjectType] = useState(pre?.type ?? "");
  const [subject, setSubject] = useState<Subject | null>(pre ? { id: pre.id, label: pre.label, detail: "" } : null);
  const ask = useMutation({
    mutationFn: () => post<Answer>("/ops/assistant", { message, page: "compliance", ...(subjectType && subject ? { subject_type: subjectType, subject_id: subject.id } : {}) }),
  });
  return (
    <>
      <PageHeader title="Compliance" eyebrow={projectName ?? undefined}
        subtitle="Platform safeguards are locked. Configure this project from approved templates, preview what experts will see, and publish a new version; anything else is a custom request for a compliance owner." />
      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="space-y-4">
          <NeedsProject what="its compliance workspace">{(projectId) => <ComplianceWorkspace projectId={projectId} prefill={prefill} />}</NeedsProject>
          {has("compliance.manage") && <ReviewQueue />}
          {!projectId && (
            // Without a selected project, still show the locked platform safeguards that apply to every project.
            <Card className="space-y-2" data-testid="platform-safeguards">
              <SectionHeader title="Platform safeguards" description="Mandatory on every project. Locked: no project setting can switch these off." />
              {!pol.data && pol.isLoading && <Spinner />}
              <ErrorBox error={pol.error} />
              {pol.data?.platform.map((p) => <PlatformPolicy key={p.id} p={p} />)}
            </Card>
          )}
          <p className="text-xs text-muted">Outcomes: allowed, warning, human review required, blocked. Not legal advice; the platform is not certified or claimed to be GDPR compliant.</p>
          <Card className="space-y-2">
            <SectionHeader title="External systems" description="Integrations that are disabled or simulated in this build." />
            {integ.data?.map((i) => (
              <p key={i.provider} className="text-sm"><Badge tone={i.enabled ? "warning" : "neutral"}>{i.provider}</Badge> {i.note}</p>
            ))}
          </Card>
        </div>
        <Card className="space-y-3 self-start">
          <SectionHeader title="Compliance assistant" />
          <p className="text-xs leading-relaxed text-muted">Recommends templates for {projectName ?? "the selected project"}, explains policies and the backend&apos;s findings, and suggests wording. It can&apos;t publish, change permissions or waive a finding; suggestions are only suggestions.</p>
          <Select aria-label="About" value={subjectType} onChange={(e) => { setSubjectType(e.target.value); setSubject(null); }}>{SUBJECTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
          {subject && <p className="text-xs">About: <Badge tone="info">{subject.label}</Badge></p>}
          <SubjectPicker type={subjectType} value={subject} onChange={setSubject} />
          <Textarea rows={3} aria-label="Question" placeholder="e.g. Why can't this form be published?" value={message} onChange={(e) => setMessage(e.target.value)} />
          <Button loading={ask.isPending} disabled={message.trim().length < 2} onClick={() => ask.mutate()}>Ask</Button>
          <AiWorking running={ask.isPending} title="Checking policies" detail="Reading the policy hierarchy and the backend's findings for this item." />
          <ErrorBox error={ask.error} />
          {ask.data && !ask.isPending && (
            <div className="space-y-3 border-t border-border pt-3 text-sm">
              <AiOriginBadge origin={ask.data.provider === "ai" ? "ai" : "fixture"} model={ask.data.model} label={ask.data.provider === "ai" ? "AI explanation" : undefined} />
              <p className="whitespace-pre-wrap leading-relaxed">{ask.data.answer}</p>
              {ask.data.binding_findings.length > 0 && <div><p className="font-medium">Binding findings (from the backend)</p><p className="text-xs text-muted">These come from the policy service, not the AI, and decide what is blocked.</p><FindingList findings={ask.data.binding_findings} /></div>}
              {ask.data.suggestions.length > 0 && <Callout tone="neutral" title="AI suggestions (not binding)"><ul className="list-disc space-y-1 pl-5">{ask.data.suggestions.map((s) => (
                <li key={s}>{s}{projectName && <> <button type="button" className="text-xs text-primary hover:underline"
                  onClick={() => { setPrefill({ title: "Suggested declaration", rationale: `Suggested by the assistant for: ${message}`, text: s, ai: true });
                    document.getElementById("custom-request")?.scrollIntoView({ behavior: "smooth" }); }}>Use as a custom request draft</button></>}</li>))}</ul></Callout>}
              {ask.data.cited_policy_ids.length > 0 && <p className="text-xs text-muted">Cited: {ask.data.cited_policy_ids.join(", ")}</p>}
              {!!ask.data.links?.length && <p className="flex flex-wrap gap-2 text-xs">{ask.data.links.map((l) => <a key={l.href} className="text-primary hover:underline" href={l.href}>{l.label}</a>)}</p>}
              {ask.data.escalation && <p className="text-xs text-muted">{ask.data.escalation}</p>}
              <p className="text-xs text-muted">{ask.data.note}</p>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
