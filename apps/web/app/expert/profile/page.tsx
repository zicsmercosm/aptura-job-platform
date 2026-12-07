"use client";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { FileUp, Plus, RefreshCw, Sparkles, Trash2 } from "lucide-react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import Link from "next/link";
import { Badge, Button, Callout, Card, ErrorBox, Field, Input, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, ApiError, post, put } from "@/lib/api";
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

type FieldKey = "full_name" | "phone" | "country" | "timezone" | "linkedin_url" | "headline" | "summary" | "years_experience" | "hourly_rate_expectation" | "weekly_availability_hours";
type Errors = Partial<Record<FieldKey, string>>;
// Input ids, in the order they appear on the page, so the first error gets focus.
const FIELD_IDS: [FieldKey, string][] = [
  ["full_name", "full_name"], ["phone", "phone"], ["country", "country"], ["timezone", "tz"], ["linkedin_url", "li"],
  ["hourly_rate_expectation", "rate"], ["weekly_availability_hours", "hours"], ["headline", "headline"], ["years_experience", "years"], ["summary", "summary"],
];
const FIELD_LABELS: Record<FieldKey, string> = {
  full_name: "Full name", phone: "Phone", country: "Country", timezone: "Time zone", linkedin_url: "LinkedIn URL", headline: "Headline",
  summary: "Summary", years_experience: "Years of experience", hourly_rate_expectation: "Hourly rate", weekly_availability_hours: "Hours / week",
};

function validTimeZone(tz: string) {
  try { new Intl.DateTimeFormat("en-GB", { timeZone: tz }); return true; } catch { return false; }
}

/** The same limits the API enforces (ProfileIn), checked before sending so every problem is shown next to its field. */
function validateProfile(f: Form): Errors {
  const e: Errors = {};
  const whole = (v: string, max: number, label: string) => {
    if (!v.trim()) return undefined;
    const n = Number(v);
    if (!Number.isFinite(n)) return `Enter ${label} as a number.`;
    if (!Number.isInteger(n)) return `Enter ${label} as a whole number.`;
    if (n < 0 || n > max) return `Enter ${label} between 0 and ${max}.`;
    return undefined;
  };
  if (f.full_name.trim().length < 2) e.full_name = "Enter your full name (at least 2 characters).";
  if (f.phone.length > 40) e.phone = "Use at most 40 characters.";
  if (f.country.length > 80) e.country = "Use at most 80 characters.";
  if (f.timezone.trim() && !validTimeZone(f.timezone.trim())) e.timezone = "Use a time zone name such as Europe/London or America/New_York.";
  if (f.linkedin_url.trim() && !/^https?:\/\/[^\s.]+\.[^\s]+$/i.test(f.linkedin_url.trim())) e.linkedin_url = "Enter a full link starting with https://";
  if (f.headline.length > 200) e.headline = "Use at most 200 characters.";
  if (f.summary.length > 3000) e.summary = "Use at most 3,000 characters.";
  const years = whole(f.years_experience, 70, "years"); if (years) e.years_experience = years;
  const hours = whole(f.weekly_availability_hours, 80, "hours"); if (hours) e.weekly_availability_hours = hours;
  if (f.hourly_rate_expectation.trim()) {
    // The parsed amount is checked (any number syntax the input accepts, e.g. 1e2), against the API's cents rule.
    const n = Number(f.hourly_rate_expectation.trim());
    if (!Number.isFinite(n) || n < 0 || Math.abs(n * 100 - Math.round(n * 100)) > 1e-6)
      e.hourly_rate_expectation = "Enter an amount such as 45 or 45.50 (up to 2 decimal places).";
    else if (n > 10000) e.hourly_rate_expectation = "Enter a rate of 10,000 or less.";
  }
  return e;
}

const NUMBER_FIELDS: [FieldKey, string, string][] = [
  ["hourly_rate_expectation", "rate", "Enter an amount such as 45 or 45.50."],
  ["weekly_availability_hours", "hours", "Enter hours as a whole number."],
  ["years_experience", "years", "Enter years as a whole number."],
];

/** Number inputs whose text the browser could not parse (validity.badInput): their value reads as empty. */
function unparsedNumbers(): Errors {
  const e: Errors = {};
  for (const [k, id, msg] of NUMBER_FIELDS) {
    const el = document.getElementById(id) as HTMLInputElement | null;
    if (el?.validity.badInput) e[k] = msg;
  }
  return e;
}

/** Maps the API's "field: message" validation error to the field it names, when it is one of the form's fields. */
function serverFieldError(error: unknown): Errors {
  if (!(error instanceof ApiError) || error.code !== "validation_error") return {};
  const m = /^([a-z_]+)(?:\.[^:]*)?: (.+)$/.exec(error.message);
  if (!m || !(m[1] in FIELD_LABELS)) return {};
  return { [m[1] as FieldKey]: m[2] };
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
  const [errors, setErrors] = useState<Errors>({});
  const [justConfirmed, setJustConfirmed] = useState(false);
  const fileRef = useRef<HTMLInputElement>(null);
  // Bumped on every change to the form, so a save that finishes after further edits does not claim they are confirmed.
  const revision = useRef(0);

  useEffect(() => {
    if (!p) return;
    const ex = p.extraction?.created_at ?? null;
    if (!form) { setForm(fromProfile(p, !p.profile_confirmed_at)); setLoadedExtraction(ex); }
    else if (!p.profile_confirmed_at && ex && ex !== loadedExtraction) { revision.current += 1; setForm(fromProfile(p, true)); setLoadedExtraction(ex); toast.success("We've pre-filled your profile from your CV. Please check it."); }
  }, [p]); // eslint-disable-line react-hooks/exhaustive-deps

  const upload = useMutation({
    mutationFn: (file: File) => { const f = new FormData(); f.append("file", file); return api("/me/documents/cv", { method: "POST", form: f }); },
    onSuccess: () => qc.invalidateQueries({ queryKey: ["profile"] }),
  });
  const retry = useMutation({ mutationFn: (id: string) => post(`/me/documents/${id}/retry`), onSuccess: () => qc.invalidateQueries({ queryKey: ["profile"] }) });
  const save = useMutation({
    mutationFn: ({ f }: { f: Form; rev: number }) => put<Profile>("/me/profile", {
      ...f,
      linkedin_url: f.linkedin_url || null, phone: f.phone || null, country: f.country || null, timezone: f.timezone || null,
      headline: f.headline || null, summary: f.summary || null,
      years_experience: f.years_experience ? Number(f.years_experience) : null,
      hourly_rate_expectation: f.hourly_rate_expectation ? Number(f.hourly_rate_expectation) : null,
      weekly_availability_hours: f.weekly_availability_hours ? Number(f.weekly_availability_hours) : null,
      skills: f.skills.filter((s) => s.name.trim()).map((s) => ({ name: s.name, evidence: s.evidence || null })),
      domains: f.domains.filter((s) => s.name.trim()).map((s) => ({ name: s.name, evidence: s.evidence || null })),
    }),
    onSuccess: (saved, { rev }) => {
      // Show the confirmed state from the API's own answer, then refresh everything that depends on the profile.
      qc.setQueryData(["profile"], saved);
      qc.invalidateQueries();
      setErrors({});
      // Only when the form still holds what was sent: later edits are not confirmed yet.
      const unchanged = rev === revision.current;
      setJustConfirmed(unchanged);
      toast.success(unchanged ? "Profile saved and confirmed" : "Profile saved. You have changed it since; confirm again to save those changes.");
      if (next?.startsWith("/")) router.push(next);
    },
    onError: (err) => {
      const fe = serverFieldError(err);
      setErrors(fe);
      focusFirst(fe);
    },
  });

  function focusFirst(e: Errors) {
    const first = FIELD_IDS.find(([k]) => e[k]);
    if (first) document.getElementById(first[1])?.focus();
  }

  if (isLoading || !p || !form) return <Spinner />;
  const replaceForm = (f: Form) => { revision.current += 1; setForm(f); if (justConfirmed) setJustConfirmed(false); };
  const set = (patch: Partial<Form>) => {
    revision.current += 1;
    setForm({ ...form, ...patch });
    // Clear an error as soon as its field is edited; the rest stay until the next attempt.
    const touched = Object.keys(patch).filter((k) => k in errors);
    if (touched.length) setErrors(Object.fromEntries(Object.entries(errors).filter(([k]) => !touched.includes(k))));
    if (justConfirmed) setJustConfirmed(false);
  };
  const submit = () => {
    // A number field holding text the browser cannot parse reports "" to the page; without this check the save would
    // silently clear the stored value.
    const e: Errors = { ...unparsedNumbers(), ...validateProfile(form) };
    setErrors(e);
    if (Object.keys(e).length) { focusFirst(e); return; }
    save.mutate({ f: form, rev: revision.current });
  };
  const errorList = FIELD_IDS.filter(([k]) => errors[k]);
  const serverHandled = Object.keys(serverFieldError(save.error)).length > 0;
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
            {p.profile_confirmed_at && <Button size="sm" variant="ghost" onClick={() => replaceForm(fromProfile(p, true))}>Use extracted data</Button>}
          </div>
        )}
        <ErrorBox error={upload.error} />
      </Card>

      <form className="space-y-6" noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}>
        <Card className="space-y-4">
          <h2 className="font-semibold">Personal details</h2>
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Full name" htmlFor="full_name" error={errors.full_name}><Input id="full_name" required value={form.full_name} onChange={(e) => set({ full_name: e.target.value })} /></Field>
            <Field label="Phone" htmlFor="phone" error={errors.phone}><Input id="phone" value={form.phone} onChange={(e) => set({ phone: e.target.value })} /></Field>
            <Field label="Country" htmlFor="country" error={errors.country}><Input id="country" value={form.country} onChange={(e) => set({ country: e.target.value })} /></Field>
            <Field label="Time zone" htmlFor="tz" error={errors.timezone}><Input id="tz" placeholder="e.g. Europe/London" value={form.timezone} onChange={(e) => set({ timezone: e.target.value })} /></Field>
            <Field label="LinkedIn URL" htmlFor="li" error={errors.linkedin_url}><Input id="li" type="url" value={form.linkedin_url} onChange={(e) => set({ linkedin_url: e.target.value })} /></Field>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Hourly rate (USD)" htmlFor="rate" error={errors.hourly_rate_expectation}><Input id="rate" type="number" inputMode="decimal" min={0} max={10000} step="0.01" value={form.hourly_rate_expectation} onChange={(e) => set({ hourly_rate_expectation: e.target.value })} /></Field>
              <Field label="Hours / week" htmlFor="hours" error={errors.weekly_availability_hours}><Input id="hours" type="number" inputMode="numeric" min={0} max={80} step={1} value={form.weekly_availability_hours} onChange={(e) => set({ weekly_availability_hours: e.target.value })} /></Field>
            </div>
          </div>
        </Card>
        <Card className="space-y-4">
          <h2 className="font-semibold">Professional profile</h2>
          <div className="grid gap-4 sm:grid-cols-[1fr_160px]">
            <Field label="Headline" htmlFor="headline" error={errors.headline}><Input id="headline" placeholder="e.g. Clinical pharmacist" value={form.headline} onChange={(e) => set({ headline: e.target.value })} /></Field>
            <Field label="Years of experience" htmlFor="years" error={errors.years_experience}><Input id="years" type="number" inputMode="numeric" min={0} max={70} step={1} value={form.years_experience} onChange={(e) => set({ years_experience: e.target.value })} /></Field>
          </div>
          <Field label="Summary" htmlFor="summary" error={errors.summary}><Textarea id="summary" rows={3} value={form.summary} onChange={(e) => set({ summary: e.target.value })} /></Field>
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
        {errorList.length > 0 && (
          <Callout tone="danger" role="alert" title={errorList.length === 1 ? "Check 1 field before confirming" : `Check ${errorList.length} fields before confirming`}>
            <ul className="mt-1 list-disc space-y-0.5 pl-5">
              {errorList.map(([k, id]) => <li key={k}><a className="underline" href={`#${id}`} onClick={(ev) => { ev.preventDefault(); document.getElementById(id)?.focus(); }}>{FIELD_LABELS[k]}</a>: {errors[k]}</li>)}
            </ul>
            <p className="mt-1.5 text-xs">Nothing was saved yet. Everything you entered is still here.</p>
          </Callout>
        )}
        {!serverHandled && <ErrorBox error={save.error} />}
        {justConfirmed && !save.isPending && (
          <Callout tone="success" role="status" title="Profile confirmed" action={<Link className="text-sm font-medium text-primary underline" href="/expert/jobs">Find work</Link>}>
            Saved as version {p.profile_version}. You can now apply for work.
          </Callout>
        )}
        <div className="flex items-center justify-end gap-3">
          {processing && <p className="text-xs text-muted">You can confirm once your CV has been read.</p>}
          {save.isPending && <p role="status" className="text-xs text-muted">Saving your profile…</p>}
          <Button type="submit" loading={save.isPending} disabled={!!processing}>{p.profile_confirmed_at ? "Save changes" : "Confirm profile"}</Button>
        </div>
      </form>
    </>
  );
}

export default function ProfilePage() {
  return <Suspense><ProfileEditor /></Suspense>;
}
