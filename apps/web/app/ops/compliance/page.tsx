"use client";
import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { Badge, Button, Card, ErrorBox, FindingList, Input, PageHeader, Select, Spinner, Textarea } from "@/components/ui";
import { api, post } from "@/lib/api";

type Platform = { id: string; version: string; title: string; text: string; declaration: string | null };
type Policies = { levels: string[]; outcomes: string[]; platform: Platform[] };
type Integration = { provider: string; enabled: boolean; note: string };
type Answer = { provider: string; model: string | null; answer: string; cited_policy_ids: string[]; suggestions: string[]; note: string;
  binding_findings: { code: string; policy_id: string; policy_version: string; severity: string; field: string | null; explanation: string; resolution: string }[] };

const SUBJECTS = [["", "No specific item"], ["project", "Project"], ["assessment_version", "Assessment version"], ["proposal_form", "Proposal form"],
  ["attempt", "Assessment attempt"], ["proposal", "Proposal"]] as const;

export default function Compliance() {
  const pol = useQuery({ queryKey: ["policies"], queryFn: () => api<Policies>("/compliance/policies") });
  const integ = useQuery({ queryKey: ["integrations"], queryFn: () => api<Integration[]>("/ops/integrations") });
  const [message, setMessage] = useState("");
  const [subjectType, setSubjectType] = useState("");
  const [subjectId, setSubjectId] = useState("");
  const ask = useMutation({
    mutationFn: () => post<Answer>("/ops/assistant", { message, ...(subjectType && subjectId ? { subject_type: subjectType, subject_id: subjectId.trim() } : {}) }),
  });
  return (
    <>
      <PageHeader title="Compliance" subtitle="One shared policy service checks publication, assessment start, submission, onboarding and staffing. Levels: platform (mandatory) → project → assessment → proposal; lower levels can only add rules." />
      <div className="grid gap-6 lg:grid-cols-[1fr_380px]">
        <div className="space-y-4">
          <Card className="space-y-3">
            <h2 className="font-semibold">Platform-mandatory policies</h2>
            {pol.isLoading ? <Spinner /> : <ErrorBox error={pol.error} />}
            {pol.data?.platform.map((p) => (
              <div key={p.id} className="rounded-lg border border-border p-3 text-sm">
                <p className="font-medium">{p.title} <Badge>{p.id} v{p.version}</Badge></p>
                <p className="mt-1">{p.text}</p>
                {p.declaration && <p className="mt-1 text-xs text-muted">Declaration at submission: “{p.declaration}”</p>}
              </div>
            ))}
            <p className="text-xs text-muted">Outcomes: allowed, warning, human review required, blocked. Not legal advice; the platform is not certified or claimed to be GDPR compliant.</p>
          </Card>
          <Card className="space-y-2">
            <h2 className="font-semibold">External systems</h2>
            {integ.data?.map((i) => (
              <p key={i.provider} className="text-sm"><Badge tone={i.enabled ? "warning" : "neutral"}>{i.provider}</Badge> {i.note}</p>
            ))}
          </Card>
        </div>
        <Card className="space-y-3 self-start">
          <h2 className="font-semibold">Compliance assistant</h2>
          <p className="text-xs text-muted">Explains policies and the backend&apos;s findings. It can&apos;t change a policy or waive a finding; suggestions are only suggestions.</p>
          <Select aria-label="About" value={subjectType} onChange={(e) => setSubjectType(e.target.value)}>{SUBJECTS.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select>
          {subjectType && <Input aria-label="Item id" placeholder="Paste the id from the page URL" value={subjectId} onChange={(e) => setSubjectId(e.target.value)} />}
          <Textarea rows={3} aria-label="Question" placeholder="e.g. Why can't this form be published?" value={message} onChange={(e) => setMessage(e.target.value)} />
          <Button loading={ask.isPending} disabled={message.trim().length < 2} onClick={() => ask.mutate()}>Ask</Button>
          <ErrorBox error={ask.error} />
          {ask.data && (
            <div className="space-y-2 text-sm">
              <Badge tone={ask.data.provider === "ai" ? "info" : "neutral"}>{ask.data.provider === "ai" ? `AI · ${ask.data.model}` : "Fixture (no model configured)"}</Badge>
              <p className="whitespace-pre-wrap">{ask.data.answer}</p>
              {ask.data.binding_findings.length > 0 && <div><p className="font-medium">Binding findings (from the backend)</p><FindingList findings={ask.data.binding_findings} /></div>}
              {ask.data.suggestions.length > 0 && <div><p className="font-medium">Suggestions</p><ul className="list-disc pl-5">{ask.data.suggestions.map((s) => <li key={s}>{s}</li>)}</ul></div>}
              {ask.data.cited_policy_ids.length > 0 && <p className="text-xs text-muted">Cited: {ask.data.cited_policy_ids.join(", ")}</p>}
              <p className="text-xs text-muted">{ask.data.note}</p>
            </div>
          )}
        </Card>
      </div>
    </>
  );
}
