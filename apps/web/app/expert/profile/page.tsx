"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileUp, Plus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, Field, Input, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import { dateTime } from "@/lib/format";
import { useProfile } from "@/lib/expert-queries";
import type { Evidenced, Profile } from "@/lib/types";

type Form = {
  full_name: string; phone: string; country: string; timezone: string; linkedin_url: string; headline: string; summary: string;
  years_experience: string; hourly_rate_expectation: string; weekly_availability_hours: string;
  skills: Evidenced[]; domains: Evidenced[]; employment: Profile["employment"]; education: Profile["education"];
};

function fromProfile(p: Profile, useExtraction: boolean): Form {
  const x = useExtraction ? p.extraction?.profile ?? {} : {};
  const pick = <T,>(confirmed: T, extracted: T | undefined) => (useExtraction && extracted ? extracted : confirmed);
  return {
    full_name: p.full_name, phone: p.phone ?? "", country: p.country ?? "", timezone: p.timezone ?? "", linkedin_url: p.linkedin_url ?? "",
    headline: pick(p.headline ?? "", x.headline ?? undefined) ?? "", summary: pick(p.summary ?? "", x.summary ?? undefined) ?? "",
    years_experience: String(pick(p.years_experience, x.years_experience ?? undefined) ?? ""),
    hourly_rate_expectation: p.hourly_rate_expectation ?? "", weekly_availability_hours: String(p.weekly_availability_hours ?? ""),
    skills: useExtraction && x.skills?.length ? x.skills : p.skills, domains: useExtraction && x.domains?.length ? x.domains : p.domains,
    employment: useExtraction && x.employment?.length ? x.employment : p.employment, education: useExtraction && x.education?.length ? x.education : p.education,
  };
}

function EvidenceList({ label, items, onChange, placeholder }: { label: string; items: Evidenced[]; onChange: (v: Evidenced[]) => void; placeholder: string }) {
  return (
    <div>
      <p className="mb-2 text-sm font-medium">{label}</p>
      <div className="space-y-2">
        {items.map((it, i) => (
          <div key={i} className="grid gap-2 sm:grid-cols-[200px_1fr_auto]">
            <Input aria-label={`${label} ${i + 1} name`} value={it.name} placeholder={placeholder} onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, name: e.target.value } : x)))} />
            <Input aria-label={`${label} ${i + 1} evidence`} value={it.evidence ?? ""} placeholder="Where it shows on your CV (optional)" onChange={(e) => onChange(items.map((x, j) => (j === i ? { ...x, evidence: e.target.value } : x)))} />
            <Button type="button" variant="ghost" size="sm" aria-label={`Remove ${it.name}`} onClick={() => onChange(items.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>
          </div>
        ))}
        <Button type="button" variant="secondary" size="sm" onClick={() => onChange([...items, { name: "", evidence: "" }])}><Plus className="size-4" /> Add</Button>
      </div>
    </div>
  );
}

function ProfileEditor() {
  const { data: p, isLoading } = useProfile();
  const qc = useQueryClient();
  const router = useRouter();
  const next = useSearchParams().get("next");
  const [form, setForm] = useState<Form | null>(null);
  const [loadedExtraction, setLoadedExtraction] = useState<string | null>(null);
  const fileRef = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!p) return;
    const ex = p.extraction?.created_at ?? null;
    if (!form) { setForm(fromProfile(p, !p.profile_confirmed_at)); setLoadedExtraction(ex); }
    else if (!p.profile_confirmed_at && ex && ex !== loadedExtraction) { setForm(fromProfile(p, true)); setLoadedExtraction(ex); toast.success("We've pre-filled your profile from your CV. Please check it."); }
  }, [p]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = useMutation({
    mutationFn: (file: File) => { const f = new FormData(); f.append("file", file); return api("/me/documents/cv", { method: "POST", form: f }); },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["profile"] }),
  });
  const retry = useMutation({ mutationFn: (id: string) => post(`/me/documents/${id}/retry`), onSuccess: () => qc.invalidateQueries({ queryKey: ["profile"] }) });
  const save = useMutation({
    mutationFn: (f: Form) => put<Profile>("/me/profile", {
      ...f,
      linkedin_url: f.linkedin_url || null, phone: f.phone || null, country: f.country || null, timezone: f.timezone || null,
      headline: f.headline || null, summary: f.summary || null,
      years_experience: f.years_experience ? Number(f.years_experience) : null,
      hourly_rate_expectation: f.hourly_rate_expectation ? Number(f.hourly_rate_expectation) : null,
      weekly_availability_hours: f.weekly_availability_hours ? Number(f.weekly_availability_hours) : null,
      skills: f.skills.filter((s) => s.name.trim()).map((s) => ({ name: s.name, evidence: s.evidence || null })),
      domains: f.domains.filter((s) => s.name.trim()).map((s) => ({ name: s.name, evidence: s.evidence || null })),
    }),
    onSuccess: () => {
      qc.invalidateQueries();
      toast.success("Profile saved and confirmed");
      if (next?.startsWith("/")) router.push(next);
    },
  });

  if (isLoading || !p || !form) return <Spinner />;
  const set = (patch: Partial<Form>) => setForm({ ...form, ...patch });
  const processing = p.cv && ["queued", "processing"].includes(p.cv.processing_status);

  return (
    <>
      <PageHeader title="Your profile" subtitle="Filled in once, reused for every application."
        actions={p.profile_confirmed_at ? <Badge tone="success">Confirmed · v{p.profile_version}</Badge> : <Badge tone="warning">Not confirmed yet</Badge>} />
      <Card className="mb-6">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="font-semibold">CV</h2>
            {p.cv ? (
              <p className="mt-1 text-sm text-muted">
                <a className="text-primary" href={`/api/v1/documents/${p.cv.id}/download`} target="_blank" rel="noreferrer">{p.cv.filename}</a> · uploaded {dateTime(p.cv.created_at)} · <StatusBadge status={p.cv.processing_status} />
              </p>
            ) : <p className="mt-1 text-sm text-muted">PDF or Word (.docx), up to 10 MB.</p>}
          </div>
          <div className="flex gap-2">
            {p.cv?.processing_status === "failed" && <Button variant="secondary" size="sm" loading={retry.isPending} onClick={() => retry.mutate(p.cv!.id)}><RefreshCw className="size-4" /> Retry</Button>}
            <input ref={fileRef} type="file" accept=".pdf,.docx,application/pdf,application/vnd.openxmlformats-officedocument.wordprocessingml.document" className="hidden"
              aria-label="CV file" data-testid="cv-input" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            <Button size="sm" variant={p.cv ? "secondary" : "primary"} loading={upload.isPending} onClick={() => fileRef.current?.click()}><FileUp className="size-4" /> {p.cv ? "Upload new CV" : "Upload CV"}</Button>
          </div>
        </div>
        <p className="mt-2 text-xs text-muted" data-testid="ai-notice">Your CV is read by an AI model to pre-fill this profile; you check and correct everything before it is used, and no decision is made by AI. <a className="underline" href="/expert/support?category=data_request">Questions about your data</a></p>
        {processing && <p className="mt-3 flex items-center gap-2 text-sm text-muted"><Spinner label="Reading your CV" /></p>}
        {p.cv?.processing_error && <p className="mt-3 text-sm text-warning">{p.cv.processing_error}</p>}
        {p.extraction && (
          <div className="mt-3 flex flex-wrap items-center gap-2 rounded-lg bg-surface-2 px-3 py-2 text-xs">
            <Sparkles className="size-4 text-primary" /> {p.extraction.source_label}
            {p.profile_confirmed_at && <Button size="sm" variant="ghost" onClick={() => setForm(fromProfile(p, true))}>Use extracted data</Button>}
          </div>
        )}
        <ErrorBox error={upload.error} />
      </Card>

      <form className="space-y-6" onSubmit={(e) => { e.preventDefault(); save.mutate(form); }}>
        <Card className="space-y-4">
          <h2 className="font-semibold">Personal details</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Full name" htmlFor="full_name"><Input id="full_name" required value={form.full_name} onChange={(e) => set({ full_name: e.target.value })} /></Field>
            <Field label="Phone" htmlFor="phone"><Input id="phone" value={form.phone} onChange={(e) => set({ phone: e.target.value })} /></Field>
            <Field label="Country" htmlFor="country"><Input id="country" value={form.country} onChange={(e) => set({ country: e.target.value })} /></Field>
            <Field label="Time zone" htmlFor="tz"><Input id="tz" placeholder="e.g. Europe/London" value={form.timezone} onChange={(e) => set({ timezone: e.target.value })} /></Field>
            <Field label="LinkedIn URL" htmlFor="li"><Input id="li" type="url" value={form.linkedin_url} onChange={(e) => set({ linkedin_url: e.target.value })} /></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Hourly rate (USD)" htmlFor="rate"><Input id="rate" type="number" min={0} value={form.hourly_rate_expectation} onChange={(e) => set({ hourly_rate_expectation: e.target.value })} /></Field>
              <Field label="Hours / week" htmlFor="hours"><Input id="hours" type="number" min={0} max={80} value={form.weekly_availability_hours} onChange={(e) => set({ weekly_availability_hours: e.target.value })} /></Field>
            </div>
          </div>
        </Card>
        <Card className="space-y-4">
          <h2 className="font-semibold">Professional profile</h2>
          <div className="grid gap-4 sm:grid-cols-[1fr_160px]">
            <Field label="Headline" htmlFor="headline"><Input id="headline" placeholder="e.g. Clinical pharmacist" value={form.headline} onChange={(e) => set({ headline: e.target.value })} /></Field>
            <Field label="Years of experience" htmlFor="years"><Input id="years" type="number" min={0} max={70} value={form.years_experience} onChange={(e) => set({ years_experience: e.target.value })} /></Field>
          </div>
          <Field label="Summary" htmlFor="summary"><Textarea id="summary" rows={3} value={form.summary} onChange={(e) => set({ summary: e.target.value })} /></Field>
          <EvidenceList label="Skills" items={form.skills} onChange={(skills) => set({ skills })} placeholder="e.g. Python" />
          <EvidenceList label="Domains" items={form.domains} onChange={(domains) => set({ domains })} placeholder="e.g. Medicine" />
          {form.employment.length > 0 && (
            <div>
              <p className="mb-2 text-sm font-medium">Experience</p>
              <ul className="space-y-2 text-sm">
                {form.employment.map((e, i) => (
                  <li key={i} className="flex items-start justify-between gap-2 rounded-lg bg-surface-2 p-3">
                    <div><p className="font-medium">{e.title}{e.organisation ? ` · ${e.organisation}` : ""}</p><p className="text-xs text-muted">{e.start ?? "?"} – {e.end ?? "?"}</p>{e.summary && <p className="mt-1 text-muted">{e.summary}</p>}</div>
                    <Button type="button" variant="ghost" size="sm" aria-label="Remove role" onClick={() => set({ employment: form.employment.filter((_, j) => j !== i) })}><Trash2 className="size-4" /></Button>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {form.education.length > 0 && (
            <div>
              <p className="mb-2 text-sm font-medium">Education</p>
              <ul className="space-y-1 text-sm">{form.education.map((e, i) => <li key={i}>{e.degree}{e.institution ? `, ${e.institution}` : ""}{e.year ? ` (${e.year})` : ""}</li>)}</ul>
            </div>
          )}
        </Card>
        <ErrorBox error={save.error} />
        <div className="flex justify-end gap-2">
          <Button type="submit" loading={save.isPending} disabled={!!processing}>{p.profile_confirmed_at ? "Save changes" : "Confirm profile"}</Button>
        </div>
      </form>
    </>
  );
}

export default function ProfilePage() {
  return <Suspense><ProfileEditor /></Suspense>;
}
