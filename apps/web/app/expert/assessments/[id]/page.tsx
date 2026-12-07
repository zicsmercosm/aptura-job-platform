"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Circle, Clock, CloudOff, Loader2 } from "lucide-react";
import { AnimatedProgress } from "@/components/motion";
import { useRouter } from "next/navigation";
import { use, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { useDraftSave } from "@/lib/use-draft-save";
import { Badge, Button, Callout, Card, DeclarationChecklist, type Declaration, ErrorBox, FindingList, Input, PageHeader, PageSkeleton, StatusBadge, Textarea } from "@/components/ui";
import { cn } from "@/lib/cn";
import { api, findingsFor, post } from "@/lib/api";

function FileAnswer({ attemptId, q, files, onUploaded, onBusy }: { attemptId: string; q: Q; files: FileRef[]; onUploaded: (f: FileRef) => void; onBusy: (id: string, busy: boolean) => void }) {
  const up = useMutation({
    mutationFn: (file: File) => { const form = new FormData(); form.append("question_id", q.id); form.append("file", file); return api<FileRef>(`/me/attempts/${attemptId}/files`, { method: "POST", form }); },
    onSuccess: onUploaded,
  });
  useEffect(() => onBusy(q.id, up.isPending), [q.id, up.isPending, onBusy]);  // submit waits for a replacement upload
  const mine = files.filter((f) => f.question_id === q.id);
  return (
    <div className="space-y-2 text-sm">
      <input type="file" aria-label={`Upload for ${q.id}`} accept={(q.allowed_types ?? []).map((t) => "." + t).join(",") || undefined}
        onChange={(e) => e.target.files?.[0] && up.mutate(e.target.files[0])} />
      <p className="text-xs text-muted">Accepted: {(q.allowed_types?.length ? q.allowed_types : ["pdf", "docx", "xlsx", "pptx", "csv", "txt", "md", "zip", "png", "jpg"]).join(", ")}. Reviewed by a person; never sent to an AI model.</p>
      {up.isPending && <p className="text-muted">Uploading…</p>}
      <ErrorBox error={up.error} />
      {mine.length > 0 && <p>Uploaded: {mine.map((f) => <a key={f.id} className="mr-2 text-primary underline" href={`/api/v1/attempt-files/${f.id}/download`}>{f.filename}</a>)} (the latest is submitted)</p>}
    </div>
  );
}

type Q = { id: string; type: "mcq" | "multi_select" | "short_text" | "long_text" | "numeric" | "url" | "file"; prompt: string; points: number; required?: boolean; allowed_types?: string[]; options?: { id: string; text: string }[]; criteria?: string[]; max_words?: number | null };
type FileRef = { id: string; filename: string; size_bytes: number; question_id?: string };
type Attempt = {
  id: string; assessment: string; instructions: string; status: string; attempt_no: number; max_attempts: number;
  deliverables: string[]; reference_files: FileRef[]; files: FileRef[];
  deadline_at: string | null; server_now: string; questions: Q[]; answers: Record<string, string | string[]>;
  final_score: number | null; passing_score: number; feedback: string[];
  draft_saved_at: string | null; required_declarations: Declaration[];
};

function useCountdown(deadline: string | null, serverNow: string | undefined) {
  const offset = useMemo(() => (serverNow ? new Date(serverNow).getTime() - Date.now() : 0), [serverNow]);
  const [left, setLeft] = useState<number | null>(null);
  useEffect(() => {
    if (!deadline) return;
    const tick = () => setLeft(Math.max(0, new Date(deadline).getTime() - (Date.now() + offset)));
    tick();
    const t = setInterval(tick, 1000);
    return () => clearInterval(t);
  }, [deadline, offset]);
  return left;
}

/** Screen-reader announcement for the countdown: changes only when a milestone is crossed, not every second. */
function timeMilestone(left: number) {
  if (left <= 0) return "Time is up.";
  if (left <= 30_000) return "30 seconds left.";
  if (left <= 60_000) return "1 minute left.";
  if (left <= 120_000) return "2 minutes left.";
  if (left <= 300_000) return "5 minutes left.";
  return "";
}

export default function TakeAssessment({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const router = useRouter();
  const qc = useQueryClient();
  const { data: a, isLoading, error } = useQuery({
    queryKey: ["attempt", id], queryFn: () => api<Attempt>(`/me/attempts/${id}`),
    refetchInterval: (q) => (q.state.data && q.state.data.status !== "in_progress" && !["passed", "failed"].includes(q.state.data.status) ? 3000 : false),
  });
  // This device's unsaved answers, one record per tab (so one tab's save never deletes another tab's unsaved work).
  const prefix = `attempt-${id}:`;
  const tabKey = useRef<string>("");
  const [answers, setAnswers] = useState<Record<string, string | string[]>>({});
  const [uploading, setUploading] = useState<Record<string, boolean>>({});
  const onBusy = useCallback((qid: string, b: boolean) => setUploading((m) => (m[qid] === b ? m : { ...m, [qid]: b })), []);
  const anyUploading = Object.values(uploading).some(Boolean);
  const [declared, setDeclared] = useState<string[]>([]);
  const [reviewing, setReviewing] = useState(false);
  const [dirty, setDirty] = useState(false);  // true after an edit, or when this device holds edits the server never acknowledged
  // Questions edited here since the server last acknowledged them. Recovery is decided by these, never by comparing
  // clocks, and autosave sends only these, so a stale tab can't overwrite answers it never touched.
  const edited = useRef<Set<string>>(new Set());
  // Questions this tab has edited at all (even once saved): another tab's idle record never overrides them.
  const touched = useRef<Set<string>>(new Set());
  const [recovered, setRecovered] = useState(false);
  type Local = { answers: Record<string, string | string[]>; edited: string[]; at: number };
  const persist = useCallback((current: Record<string, string | string[]>) => {
    if (!tabKey.current) return;
    if (edited.current.size === 0) { localStorage.removeItem(tabKey.current); return; }
    const mine = [...edited.current];
    localStorage.setItem(tabKey.current, JSON.stringify({ answers: Object.fromEntries(mine.map((q) => [q, current[q]])), edited: mine, at: Date.now() } satisfies Local));
  }, []);
  useEffect(() => {
    if (!a) return;
    // This tab's record key survives a reload of the tab (sessionStorage) and is new in a new tab.
    let tab = sessionStorage.getItem(prefix + "tab");
    if (!tab) { tab = Math.random().toString(36).slice(2); sessionStorage.setItem(prefix + "tab", tab); }
    tabKey.current = prefix + tab;
    // The server's draft is the starting point; unsaved answers from this device's records are laid over it (oldest
    // first), so neither a newer draft from another device nor unsaved local edits are lost. Another tab's record is
    // taken over only once it has been idle for a while (that tab was closed or can't save); a busy tab keeps its own.
    const STALE_MS = 2 * 60_000;
    const records: { key: string; rec: Local }[] = [];
    // The single record of earlier versions: a raw answer map, or {answers, at}. Its answers are recovered where they
    // differ from the server's draft, then the old key is removed.
    const legacyRaw = localStorage.getItem(`attempt-${id}`);
    if (legacyRaw) {
      try {
        const old = JSON.parse(legacyRaw) as Record<string, unknown> | null;
        const map = (old && typeof old === "object" && "answers" in old && typeof old.answers === "object" ? old.answers : old) as Record<string, string | string[]> | null;
        const srv = a.answers ?? {};
        const changed = Object.keys(map ?? {}).filter((q) => JSON.stringify(map![q]) !== JSON.stringify(srv[q] ?? null));
        // Always listed, so it is removed below even when nothing differs (its answers are then already saved).
        records.push({ key: `attempt-${id}`, rec: { answers: map ?? {}, edited: changed, at: 0 } });
      } catch { /* unreadable: nothing to recover */ }
    }
    for (let i = 0; i < localStorage.length; i++) {
      const key = localStorage.key(i);
      if (!key || !key.startsWith(prefix) || key === prefix + "tab") continue;
      try {
        const rec = JSON.parse(localStorage.getItem(key) ?? "null") as Local | null;
        const mine = key === tabKey.current;
        if (rec && Array.isArray(rec.edited) && rec.answers && (mine || Date.now() - (rec.at ?? 0) > STALE_MS)) records.push({ key, rec });
      } catch { /* ignore a corrupt record */ }
    }
    records.sort((x, y) => (x.rec.at ?? 0) - (y.rec.at ?? 0));
    const pending: Record<string, string | string[]> = {};
    for (const { rec } of records) for (const q of rec.edited) if (rec.answers[q] !== undefined) pending[q] = rec.answers[q];
    const server = a.answers ?? {};
    edited.current = new Set(Object.keys(pending));
    const merged = { ...server, ...pending };
    setAnswers(merged);
    setDirty(edited.current.size > 0);
    setRecovered(Object.keys(pending).some((q) => JSON.stringify(server[q]) !== JSON.stringify(pending[q])));
    persist(merged);
    for (const { key } of records) if (key !== tabKey.current) localStorage.removeItem(key);
  }, [a?.id]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (dirty) persist(answers); }, [answers, dirty, persist]);
  // Server-side draft: the edited answers are saved a moment after each change, so they survive a new device or a
  // cleared browser.
  const inProgress = a?.status === "in_progress";
  const latestAnswers = useRef(answers);
  latestAnswers.current = answers;
  // A record from another tab that was still busy at load is taken over once it goes idle, without a reload. Answers
  // edited in this tab win; the other tab's answers fill only questions this tab hasn't touched.
  useEffect(() => {
    if (a?.status !== "in_progress") return;
    const STALE_MS = 2 * 60_000;
    const t = setInterval(() => {
      const adopted: Record<string, string | string[]> = {};
      const keys: string[] = [];
      const idle: Local[] = [];
      for (let i = 0; i < localStorage.length; i++) {
        const key = localStorage.key(i);
        if (!key || !key.startsWith(prefix) || key === prefix + "tab" || key === tabKey.current) continue;
        try {
          const rec = JSON.parse(localStorage.getItem(key) ?? "null") as Local | null;
          if (!rec || !Array.isArray(rec.edited) || !rec.answers || Date.now() - (rec.at ?? 0) <= STALE_MS) continue;
          idle.push(rec);
          keys.push(key);
        } catch { /* ignore a corrupt record */ }
      }
      if (!keys.length) return;
      idle.sort((x, y) => (x.at ?? 0) - (y.at ?? 0));  // oldest first, so the newest unsaved answer wins
      for (const rec of idle) for (const q of rec.edited) {
        if (rec.answers[q] !== undefined && !edited.current.has(q) && !touched.current.has(q)) adopted[q] = rec.answers[q];
      }
      for (const q of Object.keys(adopted)) edited.current.add(q);
      const next = { ...latestAnswers.current, ...adopted };
      persist(next);  // copied into this tab's record before the idle records are removed
      keys.forEach((k) => localStorage.removeItem(k));
      if (Object.keys(adopted).length) { setAnswers(next); setDirty(true); setRecovered(true); }
    }, 30_000);
    return () => clearInterval(t);
  }, [a?.status, prefix, persist]); // eslint-disable-line react-hooks/exhaustive-deps
  const unsaved = useMemo(() => Object.fromEntries([...edited.current].map((q) => [q, answers[q] ?? null])), [answers]);
  const onSaved = useCallback((snap: Record<string, string | string[] | null>) => {
    // An answer stays unsaved if it wasn't in the snapshot or has changed since.
    const now = latestAnswers.current;
    edited.current = new Set([...edited.current].filter((q) => !(q in snap) || JSON.stringify(now[q] ?? null) !== JSON.stringify(snap[q])));
    persist(now);
  }, [persist]);
  // Each save reads what is still unsaved at send time, so a save queued during a request never resends an answer
  // that request settled (it could overwrite a newer value saved elsewhere).
  const readUnsaved = useCallback(() => {
    if (edited.current.size === 0) return null;
    const now = latestAnswers.current;
    return Object.fromEntries([...edited.current].map((q) => [q, now[q] ?? null])) as Record<string, string | string[] | null>;
  }, []);
  const draft = useDraftSave(`/me/attempts/${id}/draft`, unsaved, inProgress && Object.keys(unsaved).length > 0, dirty,
                             a?.draft_saved_at ?? null, 1500, onSaved, readUnsaved);
  const left = useCountdown(a?.deadline_at ?? null, a?.server_now);
  const submit = useMutation({
    mutationFn: () => post<Attempt>(`/me/attempts/${id}/submit`, { answers, declarations: declared }),
    onSuccess: (res) => {
      Object.keys(localStorage).filter((k) => k.startsWith(prefix)).forEach((k) => localStorage.removeItem(k));
      edited.current = new Set();
      qc.setQueryData(["attempt", id], res); qc.invalidateQueries({ predicate: (q) => q.queryKey[0] !== "attempt" }); },
    onError: () => setReviewing(true),  // show the findings next to the declarations and answers
  });
  useEffect(() => { if (left === 0 && a?.status === "in_progress" && !submit.isPending) submit.mutate(); }, [left]); // eslint-disable-line react-hooks/exhaustive-deps

  if (isLoading) return <PageSkeleton label="Loading assessment" rows={2} />;
  if (!a) return <ErrorBox error={error} />;
  const set = (qid: string, v: string | string[]) => { edited.current.add(qid); touched.current.add(qid); setAnswers((prev) => ({ ...prev, [qid]: v })); setDirty(true); };
  const answered = a.questions.filter((q) => { const v = answers[q.id]; return Array.isArray(v) ? v.length > 0 : !!v?.toString().trim(); }).length;

  if (a.status !== "in_progress") {
    const decided = ["passed", "failed"].includes(a.status);
    return (
      <>
        <PageHeader title={a.assessment} subtitle={`Attempt ${a.attempt_no} of ${a.max_attempts}`} actions={<StatusBadge status={decided ? a.status : "submitted"} />} />
        <Card>
          {decided ? (
            <>
              <p className="tnum text-3xl font-semibold tracking-tight">{a.final_score}%</p>
              <div className="relative mt-3 max-w-md">
                <AnimatedProgress value={a.final_score ?? 0} tone={a.status === "passed" ? "success" : "danger"} label={`Score ${a.final_score}% against a pass mark of ${a.passing_score}%`} />
                <span className="absolute -top-1 h-4 w-0.5 bg-foreground" style={{ left: `${a.passing_score}%` }} aria-hidden title="Pass mark" />
              </div>
              <p className="mt-2 text-sm text-muted">Pass mark {a.passing_score}%. {a.status === "passed" ? "Well done – this result carries over to future jobs that use this assessment." : a.attempt_no < a.max_attempts ? "You can retake it from your application." : "You have used all attempts."}</p>
              {a.feedback.length > 0 && <div className="mt-4 space-y-2">{a.feedback.map((f, i) => <p key={i} className="rounded-lg bg-surface-2 p-3 text-sm">{f}</p>)}</div>}
            </>
          ) : (
            <p className="flex items-start gap-2 text-sm"><CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden />Submitted. A person reviews written and practical answers before any decision; you&apos;ll get a notification with the result.</p>
          )}
          <Button className="mt-5" variant="secondary" onClick={() => router.push("/expert/applications")}>Back to applications</Button>
        </Card>
      </>
    );
  }

  return (
    <>
      <PageHeader title={a.assessment} subtitle={`Attempt ${a.attempt_no} of ${a.max_attempts} · pass mark ${a.passing_score}%`}
        actions={left !== null && (
          <Badge tone={left < 120_000 ? "danger" : "info"} className="tnum px-2.5 py-1 text-sm"><Clock className="size-4" aria-hidden /><span role="timer" aria-live="off">{Math.floor(left / 60000)}:{String(Math.floor((left % 60000) / 1000)).padStart(2, "0")} left</span><span className="sr-only" aria-live="polite">{timeMilestone(left)}</span></Badge>
        )} />
      {(a.instructions || a.deliverables.length > 0 || a.reference_files.length > 0) && (
        <Card className="mb-4 space-y-3 text-sm">
          <p className="text-xs font-semibold uppercase tracking-wide text-muted">Instructions</p>
          {a.instructions && <p className="whitespace-pre-wrap leading-relaxed">{a.instructions}</p>}
          {a.deliverables.length > 0 && <div className="rounded-lg bg-surface-2 p-3"><p className="font-medium">Deliverables</p><ul className="mt-1 list-disc space-y-0.5 pl-5">{a.deliverables.map((d) => <li key={d}>{d}</li>)}</ul></div>}
          {a.reference_files.length > 0 && <p>Reference files: {a.reference_files.map((f) => <a key={f.id} className="mr-2 text-primary underline" href={`/api/v1/assessment-files/${f.id}/download`}>{f.filename}</a>)}</p>}
        </Card>
      )}
      <form className="space-y-4" onSubmit={(e) => { e.preventDefault(); if (reviewing) submit.mutate(); else setReviewing(true); }}>
        {a.questions.map((q, i) => {
          const v = answers[q.id];
          const done = Array.isArray(v) ? v.length > 0 : !!v?.toString().trim();
          return (
          <Card key={q.id} id={`q-${q.id}`} className={cn("scroll-mt-20 transition-colors", done && "border-success-border/70")}>
            <fieldset>
              <legend className="mb-3 flex w-full items-start gap-2 font-medium">
                {done ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden /> : <Circle className="mt-0.5 size-4 shrink-0 text-subtle" aria-hidden />}
                <span className="min-w-0 flex-1"><span className="tnum text-muted">{i + 1}.</span> {q.prompt}{q.required && <span className="text-danger"> *</span>}<span className="sr-only">{done ? " (answered)" : " (not answered)"}</span></span>
                <span className="tnum shrink-0 text-xs font-normal text-muted">{q.points} pt{q.points === 1 ? "" : "s"}</span>
              </legend>
              {q.type === "numeric" && <Input type="number" step="any" aria-label={`Answer to question ${i + 1}`} value={(answers[q.id] as string) ?? ""} onChange={(e) => set(q.id, e.target.value)} />}
              {q.type === "url" && <Input type="url" placeholder="https://" aria-label={`Link for question ${i + 1}`} value={(answers[q.id] as string) ?? ""} onChange={(e) => set(q.id, e.target.value)} />}
              {q.type === "file" && <FileAnswer attemptId={a.id} q={q} files={a.files} onUploaded={(f) => { qc.setQueryData(["attempt", id], { ...a, files: [...a.files, f] }); set(q.id, f.id); }} onBusy={onBusy} />}
              {q.type === "mcq" && q.options?.map((o) => (
                <label key={o.id} className="mb-1.5 flex cursor-pointer items-center gap-3 rounded-lg border border-border px-3 py-2.5 transition-colors hover:border-border-strong has-[:checked]:border-primary/50 has-[:checked]:bg-primary-soft">
                  <input className="size-4 accent-[var(--primary)]" type="radio" name={q.id} value={o.id} checked={answers[q.id] === o.id} onChange={() => set(q.id, o.id)} />
                  <span className="text-sm">{o.text}</span>
                </label>
              ))}
              {q.type === "multi_select" && (
                <>
                  <p className="mb-2 text-xs text-muted">Select all that apply</p>
                  {q.options?.map((o) => {
                    const cur = (answers[q.id] as string[] | undefined) ?? [];
                    return (
                      <label key={o.id} className="mb-1.5 flex cursor-pointer items-center gap-3 rounded-lg border border-border px-3 py-2.5 transition-colors hover:border-border-strong has-[:checked]:border-primary/50 has-[:checked]:bg-primary-soft">
                        <input className="size-4 accent-[var(--primary)]" type="checkbox" checked={cur.includes(o.id)} onChange={(e) => set(q.id, e.target.checked ? [...cur, o.id] : cur.filter((x) => x !== o.id))} />
                        <span className="text-sm">{o.text}</span>
                      </label>
                    );
                  })}
                </>
              )}
              {(q.type === "short_text" || q.type === "long_text") && (
                <>
                  {q.criteria && q.criteria.length > 0 && <p className="mb-2 text-xs text-muted">Assessed on: {q.criteria.join(", ")}</p>}
                  <Textarea aria-label={`Answer to question ${i + 1}`} rows={q.type === "long_text" ? 8 : 3} value={(answers[q.id] as string) ?? ""} maxLength={20000} onChange={(e) => set(q.id, e.target.value)} />
                </>
              )}
              <FindingList findings={findingsFor(submit.error, `answers.${q.id}`)} />
            </fieldset>
          </Card>
          );
        })}
        {reviewing && (
          <Card className="space-y-4 border-primary/40 ring-1 ring-primary/15" aria-label="Review and confirm">
            <h2 className="text-[15px] font-semibold">Review and confirm</h2>
            <p className="text-sm"><span className="tnum">{answered} of {a.questions.length}</span> questions answered.
              {a.questions.filter((q) => q.required && !answers[q.id]?.toString().trim()).length > 0 && <span className="font-medium text-danger"> Some required questions are still empty.</span>}</p>
            {answered < a.questions.length && (
              <ul className="flex flex-wrap gap-1.5 text-xs" aria-label="Unanswered questions">{a.questions.map((q, i) => {
                const v = answers[q.id]; const done = Array.isArray(v) ? v.length > 0 : !!v?.toString().trim();
                return done ? null : <li key={q.id}><a href={`#q-${q.id}`} className="inline-flex rounded-md bg-warning-soft px-2 py-1 font-medium text-warning hover:underline">Question {i + 1}</a></li>;
              })}</ul>
            )}
            <DeclarationChecklist items={a.required_declarations} checked={declared} onChange={setDeclared} />
            <p className="text-xs text-muted">Declarations are recorded with the policy version shown. They are not consent to data processing.</p>
          </Card>
        )}
        <ErrorBox error={submit.error} />
        {recovered && <Callout tone="warning">Answers you changed on this device but hadn&apos;t saved yet were restored. Check them before you submit.</Callout>}
        <div className="sticky bottom-20 z-10 -mx-1 sm:bottom-0 sm:mr-28 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-border bg-surface/95 px-3 py-2.5 shadow-card backdrop-blur">
          <div className="min-w-0 flex-1 space-y-1.5 text-sm">
            <div className="flex max-w-xs items-center gap-2">
              <AnimatedProgress size="sm" value={answered} max={a.questions.length} tone="success" label={`${answered} of ${a.questions.length} questions answered`} />
              <span className="tnum shrink-0 text-xs text-muted">{answered}/{a.questions.length}</span>
            </div>
            <p className="flex items-center gap-1.5 text-xs text-muted" role="status" aria-live="polite">
              {draft.error ? <span className="flex items-center gap-1.5 text-danger"><CloudOff className="size-3.5" aria-hidden />Draft not saved to the server (kept on this device). <button type="button" className="font-medium underline" onClick={draft.retry}>Retry</button></span>
                : draft.saving ? <><Loader2 className="size-3.5 animate-spin" aria-hidden />Saving draft…</>
                : draft.savedAt ? <><CheckCircle2 className="size-3.5 text-success" aria-hidden />Draft saved to the server {new Date(draft.savedAt).toLocaleTimeString()}</>
                : dirty ? <><AlertTriangle className="size-3.5" aria-hidden />Changes not yet saved</> : "Answers are saved to the server as you type"}
            </p>
          </div>
          <div className="flex gap-2">
            {reviewing && <Button type="button" variant="secondary" onClick={() => setReviewing(false)}>Back to answers</Button>}
            <Button type="submit" loading={submit.isPending} disabled={anyUploading || (reviewing && declared.length < a.required_declarations.length)}
              title={anyUploading ? "Wait for the upload to finish" : undefined}>{reviewing ? "Confirm and submit" : "Review and submit"}</Button>
          </div>
        </div>
      </form>
    </>
  );
}
