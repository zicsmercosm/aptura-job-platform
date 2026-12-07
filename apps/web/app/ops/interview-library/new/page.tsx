"use client";
import { useMutation } from "@tanstack/react-query";
import { Sparkles } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";
import { toast } from "sonner";
import { InterviewBuilder } from "@/components/interview-builder";
import { Button, Callout, Card, ErrorBox, Field, Input, PageHeader, Select, TagInput, Textarea } from "@/components/ui";
import { post } from "@/lib/api";
import { emptyVersion, type InterviewDefinition, type VersionBody } from "@/lib/interviews";

export default function NewInterview() {
  const router = useRouter();
  const [meta, setMeta] = useState({ name: "", description: "", domain: "", competencies: [] as string[], visibility: "invitation" as "catalogue" | "invitation" });
  const [purpose, setPurpose] = useState("");
  const [v, setV] = useState<VersionBody>(emptyVersion());
  const [dropped, setDropped] = useState<{ prompt: string; reason: string }[]>([]);
  const draft = useMutation({
    mutationFn: () => post<{ provider: string; version: VersionBody; dropped: { prompt: string; reason: string }[]; note: string }>("/ops/interview-library/draft",
      { name: meta.name, domain: meta.domain || null, competencies: meta.competencies, purpose, duration_minutes: v.duration_minutes }),
    onSuccess: (r) => { setV({ ...emptyVersion(), ...r.version }); setDropped(r.dropped); toast.success(r.provider === "ai" ? "AI draft added" : "Template draft added", { description: r.note }); },
    onError: (e) => toast.error((e as Error).message),
  });
  const create = useMutation({
    mutationFn: () => post<InterviewDefinition>("/ops/interview-library", { ...meta, domain: meta.domain || null, version: v }),
    onSuccess: (d) => { toast.success("Interview saved as a draft"); router.push(`/ops/interview-library/${d.id}`); },
  });
  return (
    <>
      <PageHeader title="New interview" subtitle="Saved as draft version 1. Preview it, then publish when it's ready." />
      <div className="space-y-6">
        <Card className="space-y-4">
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Name" htmlFor="nm" required><Input id="nm" value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></Field>
            <Field label="Domain" htmlFor="dm"><Input id="dm" value={meta.domain} onChange={(e) => setMeta({ ...meta, domain: e.target.value })} placeholder="e.g. Software engineering" /></Field>
          </div>
          <Field label="Description" htmlFor="ds"><Textarea id="ds" rows={2} value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} /></Field>
          <div className="grid gap-4 sm:grid-cols-[1fr_240px]">
            <Field label="Competencies" htmlFor="cp" hint="Press Enter after each. Questions and follow-ups must map to these."><TagInput id="cp" value={meta.competencies} onChange={(competencies) => setMeta({ ...meta, competencies })} placeholder="e.g. Code review" /></Field>
            <Field label="Who can start it" htmlFor="vs"><Select id="vs" value={meta.visibility} onChange={(e) => setMeta({ ...meta, visibility: e.target.value as "catalogue" | "invitation" })}>
              <option value="invitation">Invitation only (or where a job requires it)</option><option value="catalogue">Catalogue: any expert</option></Select></Field>
          </div>
        </Card>
        <Card className="space-y-3">
          <p className="font-semibold">Draft with AI (optional)</p>
          <Field label="Purpose" htmlFor="pp" hint="What should this interview establish? The draft uses only this, the name and the competencies."><Textarea id="pp" rows={2} value={purpose} onChange={(e) => setPurpose(e.target.value)} /></Field>
          <Button variant="secondary" size="sm" disabled={meta.name.length < 3 || !meta.competencies.length} loading={draft.isPending} onClick={() => draft.mutate()}><Sparkles className="size-4" aria-hidden />Generate draft</Button>
          {dropped.length > 0 && <Callout tone="warning" title={`${dropped.length} suggested question(s) were dropped`}><ul className="list-disc pl-5">{dropped.map((d) => <li key={d.prompt}>{d.prompt}: {d.reason}</li>)}</ul></Callout>}
        </Card>
        <Card><InterviewBuilder v={v} onChange={setV} competencies={meta.competencies} /></Card>
        <ErrorBox error={create.error} />
        <div className="flex justify-end"><Button loading={create.isPending} disabled={meta.name.length < 3} onClick={() => create.mutate()}>Save draft</Button></div>
      </div>
    </>
  );
}
