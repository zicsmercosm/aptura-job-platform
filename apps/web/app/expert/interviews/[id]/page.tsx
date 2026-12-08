"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Circle, Clock, MessageSquarePlus, Mic, Square, Upload, UserCheck } from "lucide-react";
import { AnimatedProgress } from "@/components/motion";
import { use, useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, ErrorBox, PageHeader, PageSkeleton, StatusBadge, Textarea } from "@/components/ui";
import { ApiError, api, post, put } from "@/lib/api";
import { InterviewDeclarations, allTicked, type InterviewDeclaration } from "@/components/interview-declarations";
import { LiveInterview } from "@/components/live-interview";

type Answer = { text?: string; transcript_source?: "typed" | "simulated"; audio_id?: string; revision?: number };
type S = { id: string; name: string; description: string; status: string; due_at: string | null;
  questions: { id: string; prompt: string; max_minutes: number; type?: string; required?: boolean; followup?: boolean }[];
  answers: Record<string, Answer>; outcome: string | null; feedback: string | null;
  version?: number | null; instructions?: string | null; answer_formats?: string[]; adaptive?: boolean; followups_left?: number;
  started_at?: string | null; deadline_at?: string | null; server_now?: string; duration_minutes?: number | null; attempt_no?: number;
  timing?: { finalised_by?: string; unanswered?: string[]; extra_minutes?: number; technical_failure?: boolean }; valid_until?: string | null; voided_reason?: string | null; note?: string;
  format?: "async" | "live"; mode?: "live" | "written" | null; declarations?: InterviewDeclaration[] };

/** Server-anchored countdown. Lives in its own component so the one-second tick never re-renders the answer editors. */
function Countdown({ deadline, serverNow, onExpire }: { deadline: string; serverNow: string; onExpire: () => void }) {
  const offset = useRef(new Date(serverNow).getTime() - Date.now());
  useEffect(() => { offset.current = new Date(serverNow).getTime() - Date.now(); }, [serverNow]);
  const left = () => Math.max(0, new Date(deadline).getTime() - (Date.now() + offset.current));
  const [ms, setMs] = useState(left);
  const warned = useRef(false);
  const expired = useRef(false);
  useEffect(() => {
    // A new deadline (ops added time) re-arms the warning and the expiry.
    warned.current = false;
    expired.current = false;
    const t = setInterval(() => {
      const m = left();
      setMs(m);
      if (m <= 60_000 && m > 0 && !warned.current) { warned.current = true; toast.warning("One minute left", { description: "Your saved answers are submitted automatically when time runs out." }); }
      if (m === 0 && !expired.current) { expired.current = true; onExpire(); }
    }, 1000);
    return () => clearInterval(t);
  }, [deadline]); // eslint-disable-line react-hooks/exhaustive-deps
  const mm = Math.floor(ms / 60_000), ss = Math.floor((ms % 60_000) / 1000);
  const low = ms <= 60_000;
  return (
    <div className={`sticky top-16 z-10 flex items-center justify-between gap-3 rounded-lg border px-3 py-2 text-sm shadow-card backdrop-blur ${low ? "border-danger/50 bg-danger-soft/95" : "border-border bg-surface/95"}`} data-testid="interview-countdown">
      <span className="flex items-center gap-2"><Clock className="size-4" aria-hidden />Time left</span>
      <span className={`tnum text-base font-semibold ${low ? "text-danger" : ""}`} aria-hidden>{mm}:{String(ss).padStart(2, "0")}</span>
      {/* Screen readers hear the warning once rather than every second. */}
      <span className="sr-only" aria-live="assertive">{low && ms > 0 ? "One minute left" : ms === 0 ? "Time is up" : ""}</span>
    </div>
  );
}

// Saves anything unsaved; resolves true when the stored answer matches what the expert typed.
// What this page has confirmed for a question: the stored revision and recording it saved or loaded itself.
type Snap = { revision: number | null; audio_id: string | null };
const snap = (a: Answer | undefined): Snap => ({ revision: a?.revision ?? null, audio_id: a?.audio_id ?? null });
// A flush resolves to the confirmed snapshot once everything is saved, or null when something isn't.
type Flush = () => Promise<Snap | null>;
// The form the server stores a typed answer in (trimmed, at most 6000 characters), for "is it saved?" comparisons.
// The server trims a typed answer and accepts at most 6000 characters (code points, so an emoji counts once). Longer
// text is not sent at all: the expert sees the limit instead of a silently shortened answer.
const MAX_ANSWER_CHARS = 6000;
const stored_form = (t: string) => t.trim();
const tooLong = (t: string) => [...t.trim()].length > MAX_ANSWER_CHARS;
// Slightly under the server's 15-second grace period for saves sent at the deadline.
const FLUSH_WAIT_MS = 12_000;

function QuestionCard({ s, q, i, editable, locked, onBusy, onTimeUp, registerFlush, deadlineAt }: { s: S; q: S["questions"][number]; i: number; editable: boolean; locked: boolean;
  onBusy: (id: string, busy: boolean) => void; onTimeUp: () => void; registerFlush: (id: string, f: Flush | null) => void; deadlineAt: number | null }) {
  const qc = useQueryClient();
  const a = s.answers[q.id] ?? {};
  const [text, setText] = useState(a.transcript_source === "typed" ? a.text ?? "" : "");
  const [recording, setRecording] = useState(false);
  const rec = useRef<MediaRecorder | null>(null);
  const stream = useRef<MediaStream | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const tearingDown = useRef(false);
  const fileRef = useRef<HTMLInputElement>(null);
  const set = (v: S) => qc.setQueryData(["interview", s.id], v);
  const timeUp = (e: unknown) => e instanceof ApiError && e.code === "interview_time_up";
  // Every save is sent at once with a revision one above the newest the server has stored (its revision comes back
  // with the answer), so ordering never depends on the browser clock. The server refuses a save at or below the stored
  // revision (409 stale_revision): a slow response can never hold back a newer answer, an older save can't land last,
  // and when another tab saved first, this tab's latest text is sent again above the stored revision.
  const textRef = useRef(text);
  textRef.current = text;
  const revision = useRef(a.revision ?? 0);
  revision.current = Math.max(revision.current, a.revision ?? 0);
  const lastSent = useRef(0);
  // Only this card's own saves (and the answer it was loaded with) count as confirmed; a newer answer that reaches the
  // shared cache from another tab or device does not, so submit reports it instead of confirming it unseen.
  const confirmed = useRef<Snap>(snap(a));
  const pending = useRef(new Set<Promise<void>>());
  // Reactive count of saves still running, including a stale-revision recovery (re-read and retry): Submit stays
  // disabled until the recovered text is stored, not just until the first request returns.
  const [inFlight, setInFlight] = useState(0);
  const stale = (e: unknown) => e instanceof ApiError && e.code === "stale_revision";
  const saveText = useMutation({
    mutationFn: (v: { quiet?: boolean; revision: number }) => put<S>(`/me/interviews/${s.id}/answers/${q.id}`, { text: textRef.current, revision: v.revision }),
    // Only the newest save's response updates the page, so a late older response can't show stale text as saved.
    onSuccess: (v, vars) => {
      // Acknowledge only what this save wrote (the text revision); the recording part stays as this page last knew it.
      if (vars.revision === lastSent.current && v.answers[q.id]?.revision === vars.revision) confirmed.current = { ...confirmed.current, revision: vars.revision };
      // A response below the revision this page has already seen (e.g. from another tab via the shared cache) is older.
      if (vars.revision === lastSent.current && vars.revision >= revision.current) set(v);
      if (!vars.quiet) toast.success("Answer saved");
    },
    onError: (e) => { if (stale(e)) return; if (timeUp(e)) onTimeUp(); else toast.error((e as Error).message); },
  });
  const save = useCallback((quiet: boolean, retries = 2): Promise<void> => {
    if (tooLong(textRef.current)) {
      if (!quiet) toast.error(`Answers can be at most ${MAX_ANSWER_CHARS} characters. Shorten this one to save it.`);
      return Promise.resolve();
    }
    revision.current += 1;
    const rev = revision.current;
    lastSent.current = rev;
    const run = saveText.mutateAsync({ quiet, revision: rev }).then(() => undefined, async (e: unknown) => {
      if (!stale(e)) return undefined;
      // Read the stored revision, then go above it.
      const fresh = await api<S>(`/me/interviews/${s.id}`).catch(() => null);
      revision.current = Math.max(revision.current, fresh?.answers[q.id]?.revision ?? 0);
      // Retry only if this is still the newest local save (a newer one already carries the latest text).
      return rev === lastSent.current && retries > 0 ? save(quiet, retries - 1) : undefined;
    });
    pending.current.add(run);
    setInFlight(pending.current.size);
    void run.finally(() => { pending.current.delete(run); setInFlight(pending.current.size); });
    return run;
  }, [saveText]); // eslint-disable-line react-hooks/exhaustive-deps
  // Progressive save: a typed answer is saved a moment after typing stops, so a refresh or the deadline loses nothing.
  const saved = a.transcript_source === "typed" ? a.text ?? "" : "";
  useEffect(() => {
    if (!editable || !text.trim() || tooLong(text) || stored_form(text) === saved) return;
    const t = setTimeout(() => void save(true), 1500);
    return () => clearTimeout(t);
  }, [text, editable]); // eslint-disable-line react-hooks/exhaustive-deps
  const formats = s.answer_formats ?? ["text", "audio"];
  // A recording that failed to upload keeps manual submit blocked until it is uploaded again (or replaced by text).
  const uploadFailed = useRef(false);
  const [failedUpload, setFailedUpload] = useState(false);  // shown, with a way to discard it
  const markUploadFailed = (v: boolean) => { uploadFailed.current = v; setFailedUpload(v); };
  const upload = useMutation({
    mutationFn: (f: File) => { const fd = new FormData(); fd.append("file", f); return api<S>(`/me/interviews/${s.id}/answers/${q.id}/audio`, { method: "POST", form: fd }); },
    onSuccess: (v) => { markUploadFailed(false); confirmed.current = { ...confirmed.current, audio_id: v.answers[q.id]?.audio_id ?? null }; set(v); toast.success("Recording saved"); },
    onError: (e) => { if (timeUp(e)) onTimeUp(); else { markUploadFailed(true); toast.error((e as Error).message); } },
  });
  const [acquiringMic, setAcquiringMic] = useState(false);  // a pending microphone request counts as busy: no submit meanwhile
  const busy = recording || acquiringMic || inFlight > 0 || saveText.isPending || upload.isPending;
  const uploadDone = useRef<Promise<unknown> | null>(null);
  useEffect(() => onBusy(q.id, busy), [q.id, busy, onBusy]);
  const releaseMic = () => {
    if (timer.current) clearTimeout(timer.current);
    stream.current?.getTracks().forEach((t) => t.stop());
    stream.current = null;
  };
  // Leaving the page stops the recorder and the microphone, and nothing is uploaded after teardown.
  // The flag is reset on (re)mount, so React's development double-mount doesn't leave uploads switched off.
  useEffect(() => {
    tearingDown.current = false;
    return () => {
      tearingDown.current = true;
      if (rec.current?.state === "recording") rec.current.stop();
      releaseMic();
      onBusy(q.id, false);
    };
  }, []); // eslint-disable-line react-hooks/exhaustive-deps
  const acquiring = useRef(false);
  const stopped = useRef<(() => void) | null>(null);
  // At the deadline the page flushes every question: unsaved text is saved and an active recording is stopped and
  // uploaded, before the server is asked to finalise. Works even if the Stop button is no longer shown.
  useEffect(() => {
    registerFlush(q.id, async () => {
      if (rec.current?.state === "recording") {
        await new Promise<void>((done) => { stopped.current = done; rec.current?.stop(); });
        stopped.current = null;
      }
      await uploadDone.current;
      if (formats.includes("text") && textRef.current.trim() && stored_form(textRef.current) !== saved) await save(true);
      await Promise.all([...pending.current]);
      const stored = qc.getQueryData<S>(["interview", s.id])?.answers[q.id];
      const textSaved = !(formats.includes("text") && textRef.current.trim() && (stored?.text ?? "") !== stored_form(textRef.current));
      const audioSaved = !uploadFailed.current || Boolean(stored?.text);
      return textSaved && audioSaved ? confirmed.current : null;
    });
    return () => registerFlush(q.id, null);
  });
  async function toggle() {
    if (recording) { rec.current?.stop(); return; }
    if (acquiring.current) return;  // one microphone request at a time
    acquiring.current = true;
    setAcquiringMic(true);
    try {
      const own = await navigator.mediaDevices.getUserMedia({ audio: true });
      // The grant may arrive after the page was left or the interview stopped being editable: release it at once.
      const live = qc.getQueryData<S>(["interview", s.id]);
      if (tearingDown.current || (live && live.status !== "in_progress")) {
        own.getTracks().forEach((t) => t.stop());
        return;
      }
      stream.current = own;
      const r = new MediaRecorder(own, { mimeType: "audio/webm" });
      const chunks: Blob[] = [];
      r.ondataavailable = (e) => chunks.push(e.data);
      // Never record past the interview's deadline: stop (and upload) when time runs out, whichever comes first.
      const cap = Math.min(q.max_minutes * 60_000, deadlineAt ? Math.max(0, deadlineAt - Date.now()) : Infinity);
      const ownTimer = setTimeout(() => r.state === "recording" && r.stop(), cap);
      r.onstop = () => {
        // Release this recorder's own stream and timer, whatever the refs point at by now.
        clearTimeout(ownTimer);
        own.getTracks().forEach((t) => t.stop());
        if (stream.current === own) stream.current = null;
        if (tearingDown.current) return;
        setRecording(false);
        uploadDone.current = upload.mutateAsync(new File(chunks, `answer-${q.id}.webm`, { type: "audio/webm" })).catch(() => undefined);
        stopped.current?.();
      };
      r.start(); rec.current = r; setRecording(true);
      timer.current = ownTimer;
    } catch {
      releaseMic();
      toast.error("Microphone not available. You can type your answer or upload a recording instead.");
    } finally {
      acquiring.current = false;
      if (!tearingDown.current) setAcquiringMic(false);
    }
  }
  return (
    <Card className="space-y-3" data-testid="interview-question">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <p className="font-medium"><span className="tnum text-muted">Q{i + 1}.</span> {q.prompt} {q.required === false && <span className="font-normal text-muted">(optional)</span>}</p>
        <span className="flex flex-wrap gap-1.5">
          {q.followup && <Badge tone="info">Follow-up</Badge>}
          {a.transcript_source === "typed" && <Badge tone="success" dot>Written answer saved</Badge>}
          {a.audio_id && <Badge tone="success" dot>Recording saved</Badge>}
          {!a.text && !a.audio_id && <Badge dot>Not answered</Badge>}
        </span>
      </div>
      <p className="text-xs text-muted">Suggested length: up to {q.max_minutes} minutes.</p>
      {recording && <p className="flex items-center gap-2 text-sm font-medium text-danger" role="status"><span className="size-2 animate-pulse rounded-full bg-danger" aria-hidden />Recording… press Stop when you&apos;re done (stops automatically after {q.max_minutes} min).</p>}
      {acquiringMic && <p className="text-sm text-muted" role="status">Waiting for microphone permission…</p>}
      {a.audio_id && <div className="space-y-1 text-sm"><audio controls src={`/api/v1/interview-audio/${a.audio_id}/download`} className="w-full" />
        {a.transcript_source === "simulated" && <p className="rounded-md border border-warning-border bg-warning-soft p-2 text-xs"><Badge tone="warning">Simulated transcript</Badge> {a.text}</p>}</div>}
      {editable ? (
        <>
          {formats.includes("text") && <Textarea rows={4} aria-label={`Written answer to question ${i + 1}`} placeholder="Type your answer" value={text} readOnly={locked} onChange={(e) => setText(e.target.value)} />}
          {formats.includes("text") && tooLong(text) && <p className="text-xs text-danger" role="alert">This answer is over {MAX_ANSWER_CHARS} characters ({[...text.trim()].length}). Shorten it to save.</p>}
          <div className="flex flex-wrap items-center gap-2">
            {formats.includes("text") && <Button size="sm" disabled={!text.trim() || locked} loading={saveText.isPending && !saveText.variables?.quiet} onClick={() => void save(false)}>Save written answer</Button>}
            {formats.includes("audio") && <>
              <Button size="sm" variant="secondary" disabled={locked} onClick={toggle} loading={upload.isPending}>{recording ? <><Square className="size-4" /> Stop</> : <><Mic className="size-4" /> Record</>}</Button>
              <Button size="sm" variant="ghost" disabled={locked} onClick={() => fileRef.current?.click()}><Upload className="size-4" /> Upload recording</Button>
              {failedUpload && <Button size="sm" variant="ghost" disabled={locked} onClick={() => markUploadFailed(false)}>Discard failed recording</Button>}
              <input ref={fileRef} type="file" hidden accept=".webm,.wav,.mp3,.m4a,.ogg" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            </>}
            {formats.includes("text") && <span className="text-xs text-muted" aria-live="polite">{saveText.isPending ? "Saving…" : text.trim() && stored_form(text) === saved ? "Saved" : ""}</span>}
          </div>
        </>
      ) : a.transcript_source === "typed" && <p className="whitespace-pre-wrap rounded-lg bg-surface-2 p-3 text-sm">{a.text}</p>}
    </Card>
  );
}

export default function Interview({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const [polling, setPolling] = useState(false);
  const q = useQuery({ queryKey: ["interview", id], queryFn: () => api<S>(`/me/interviews/${id}`),
    refetchInterval: polling ? 5_000 : false });
  const [ticked, setTicked] = useState<string[]>([]);
  const start = useMutation({ mutationFn: () => post<S>(`/me/interviews/${id}/start`, { declarations: ticked }), onSuccess: (v) => qc.setQueryData(["interview", id], v), onError: (e) => toast.error((e as Error).message) });
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const onBusy = useCallback((qid: string, b: boolean) => setBusy((m) => (m[qid] === b ? m : { ...m, [qid]: b })), []);
  const anyBusy = Object.values(busy).some(Boolean);
  // Submit sends the answers this page confirmed; the server refuses (409 answers_changed) if another tab or device saved
  // since. The page then re-reads and reloads every answer from what is stored (the newer answer replaces this tab's
  // text, which was already saved and then overwritten), so the expert sees it before submitting again.
  const [resync, setResync] = useState(0);
  const submit = useMutation({
    mutationFn: (expected: Record<string, Snap>) => post<S>(`/me/interviews/${id}/submit`, { expected }),
    onSuccess: (v) => {
      qc.setQueryData(["interview", id], v);
      // A submit that arrives after the grace period doesn't confirm anything: the attempt was closed at the deadline
      // with the answers saved by then, which may differ from what this page showed.
      if (v.timing?.finalised_by === "deadline") toast.warning("Time ran out before your submit arrived", { description: "Your answers saved by the deadline were sent for review." });
      else toast.success("Submitted for review");
    },
    onError: async (e) => {
      if (!(e instanceof ApiError && e.code === "answers_changed")) { toast.error((e as Error).message); return; }
      await qc.refetchQueries({ queryKey: ["interview", id] });
      setResync((n) => n + 1);
      toast.warning("An answer changed in another tab or device", { description: "The page now shows the saved answers. Review them and submit again." });
    },
  });
  const followup = useMutation({ mutationFn: () => post<S>(`/me/interviews/${id}/followup`), onSuccess: (v) => qc.setQueryData(["interview", id], v), onError: (e) => toast.error((e as Error).message) });
  const flushes = useRef(new Map<string, Flush>());
  // Manual submit can wait: an edit still waiting for its autosave is sent and confirmed first, so the attempt is never
  // closed on an older answer. Answers are read-only while this runs, so a checked answer can't change before submit.
  const [flushing, setFlushing] = useState(false);
  const submitNow = async () => {
    setFlushing(true);
    try {
      // Each card reports the snapshot it confirmed itself, never a newer one from the shared cache.
      const results = await Promise.all([...flushes.current.entries()].map(async ([qid, f]) => [qid, await f().catch(() => null)] as const));
      if (results.every(([, r]) => r !== null)) submit.mutate(Object.fromEntries(results) as Record<string, Snap>);
      else toast.error("Some answers aren't saved yet (a save or recording upload failed, or an answer is too long). Fix them and try again.");
    } finally { setFlushing(false); }
  };
  const registerFlush = useCallback((qid: string, f: Flush | null) => { if (f) flushes.current.set(qid, f); else flushes.current.delete(qid); }, []);
  // After time is up, keep checking until the server has finalised the attempt (an idle page also catches up).
  const [awaitingFinal, setAwaitingFinal] = useState(false);
  // A save refused with "time is up": the server has already finalised; just re-read.
  const onTimeUp = useCallback(() => { qc.invalidateQueries({ queryKey: ["interview", id] }); }, [qc, id]);
  // The countdown reached zero: flush pending text and recordings first (the server accepts them for a short grace
  // period), then re-read; the server finalises on that read.
  const onExpire = useCallback(async () => {
    // Wait for the flushes, but never past the server's grace period: a stalled upload must not stop the page from
    // picking up the final status (polling starts regardless; a flush that finishes later is simply too late).
    const flushed = Promise.all([...flushes.current.values()].map((f) => f().catch(() => undefined)));
    await Promise.race([flushed, new Promise((done) => setTimeout(done, FLUSH_WAIT_MS))]);
    setAwaitingFinal(true);
    qc.invalidateQueries({ queryKey: ["interview", id] });
  }, [qc, id]);
  const finalStatus = q.data && q.data.status !== "in_progress";
  useEffect(() => { setPolling(awaitingFinal && !finalStatus); }, [awaitingFinal, finalStatus]);
  if (q.isLoading) return <PageSkeleton label="Loading interview" rows={2} />;
  // A failed background refresh keeps the loaded interview (and its unsaved work, autosave and deadline flush) on screen.
  if (!q.data) return <ErrorBox error={q.error} />;
  const s = q.data;
  const editable = s.status === "in_progress";
  const timed = !!(s.deadline_at && s.server_now);
  // Live format: the live call (or its outcome) replaces the question list, unless the expert chose the written format.
  const liveFlow = s.format === "live" && s.mode !== "written" && s.status !== "voided" && s.status !== "decided";
  // A decided live interview keeps its read-only transcript next to the result (there are no written answers to show).
  const liveDecided = s.format === "live" && s.mode === "live" && s.status === "decided";
  const result = s.status === "decided" && <Card><p className="flex items-center gap-2 font-semibold">Result: <StatusBadge status={s.outcome ?? ""} /></p>{s.feedback && <p className="mt-1 text-sm">{s.feedback}</p>}
    {s.outcome === "passed" && <p className="mt-2 text-xs text-muted">{s.valid_until ? `Reusable qualification until ${new Date(s.valid_until).toLocaleDateString()}. ` : ""}{s.note}</p>}</Card>;
  const answered = s.questions.filter((x) => s.answers[x.id]?.text || s.answers[x.id]?.audio_id).length;
  return (
    <>
      <PageHeader title={s.name} subtitle={<span className="flex flex-wrap items-center gap-2"><StatusBadge status={s.status} />{s.version && <Badge>Version {s.version}</Badge>}{s.attempt_no && <Badge>Attempt {s.attempt_no}</Badge>}{s.status === "invited" && s.due_at && `Start by ${new Date(s.due_at).toLocaleString()}`}</span>} />
      <Card className="mb-4 space-y-2 text-sm">
        {s.description && <p>{s.description}</p>}
        {s.instructions && <p className="whitespace-pre-line">{s.instructions}</p>}
        {!liveFlow && <p className="flex flex-wrap gap-1.5">
          <Badge>{s.duration_minutes ? `${s.duration_minutes} minutes once started` : "Untimed"}</Badge>
          <Badge>{(s.answer_formats ?? ["text", "audio"]).map((f) => (f === "text" ? "written" : "recorded")).join(" or ")} answers</Badge>
          {s.adaptive && <Badge tone="info">May include follow-up questions</Badge>}
        </p>}
        {liveFlow ? <p className="flex items-start gap-2 text-muted"><UserCheck className="mt-0.5 size-4 shrink-0" aria-hidden />A spoken interview with an AI interviewer{s.duration_minutes ? `, ${s.duration_minutes} minutes once started` : ""}. A person reviews the transcript and makes the decision.</p> : <p className="flex items-start gap-2 text-muted"><UserCheck className="mt-0.5 size-4 shrink-0" aria-hidden />A person reviews every interview and makes the decision. Written answers may be summarised by an AI model to help the reviewer. Recordings are listened to by people only: we don&apos;t analyse your voice, accent or tone. Speech-to-text isn&apos;t enabled here, so if you record, also type your answer if you want it considered in writing.</p>}
        <a className="text-primary hover:underline" href="/expert/support?category=assessment_adjustment">Need an adjustment?</a>
      </Card>
      {s.status === "invited" && <InterviewDeclarations items={s.declarations ?? []} ticked={ticked} onChange={setTicked} />}
      {liveFlow && <LiveInterview id={id} durationMinutes={s.duration_minutes ? s.duration_minutes + (s.timing?.extra_minutes ?? 0) : null} declarations={ticked} declarationsReady={s.status !== "invited" || allTicked(s.declarations, ticked)} onWritten={() => void q.refetch()} />}
      {liveDecided && <div className="space-y-4">{result}<LiveInterview id={id} decided onWritten={() => void q.refetch()} /></div>}
      {s.status === "voided" && <Callout tone="neutral" title="This attempt was cancelled by the ops team">{s.voided_reason} It doesn&apos;t count against you.</Callout>}
      {liveFlow || liveDecided ? null : s.status === "invited" ? (
        <div className="space-y-2">
          {s.duration_minutes && <p className="text-sm text-muted">The {s.duration_minutes}-minute timer starts when you press Start and keeps running if you leave the page. Answers save as you go.</p>}
          <Button onClick={() => start.mutate()} loading={start.isPending} disabled={!allTicked(s.declarations, ticked)}>Start interview</Button>
        </div>
      ) : s.status !== "voided" && (
        <div className="space-y-4">
          {editable && timed && <Countdown deadline={s.deadline_at!} serverNow={s.server_now!} onExpire={onExpire} />}
          {s.timing?.finalised_by === "deadline" && (
            <Callout tone="info" title="Time ran out">Your saved answers were submitted for review.{s.timing.unanswered?.length ? ` ${s.timing.unanswered.length} question(s) had no answer; that's recorded for the reviewer, not marked automatically.` : ""}</Callout>
          )}
          <div className="flex items-center gap-3">
            <AnimatedProgress value={answered} max={s.questions.length} tone="success" label={`${answered} of ${s.questions.length} questions answered`} />
            <span className="tnum shrink-0 text-sm text-muted">{answered} of {s.questions.length} answered</span>
          </div>
          <ol className="flex flex-wrap gap-2 text-xs" aria-label="Question progress">{s.questions.map((qq, i) => {
            const done = !!(s.answers[qq.id]?.text || s.answers[qq.id]?.audio_id);
            return <li key={qq.id} className={`flex items-center gap-1 rounded-md px-2 py-1 ${done ? "bg-success-soft text-success" : "bg-surface-3 text-muted"}`}>{done ? <CheckCircle2 className="size-3.5" aria-hidden /> : <Circle className="size-3.5" aria-hidden />}Q{i + 1}<span className="sr-only">{done ? " answered" : " not answered"}</span></li>;
          })}</ol>
          {s.questions.map((qq, i) => <QuestionCard key={`${qq.id}:${resync}`} s={s} q={qq} i={i} editable={editable} locked={flushing || submit.isPending} onBusy={onBusy} onTimeUp={onTimeUp}
            registerFlush={registerFlush} deadlineAt={timed ? new Date(s.deadline_at!).getTime() - (new Date(s.server_now!).getTime() - Date.now()) : null} />)}
          {editable && s.adaptive && (s.followups_left ?? 0) > 0 && (
            <Button variant="secondary" size="sm" loading={followup.isPending} onClick={() => followup.mutate()}><MessageSquarePlus className="size-4" aria-hidden />Ask me a follow-up question ({s.followups_left} left)</Button>
          )}
          {editable && <div className="flex flex-wrap items-center gap-3">
            <Button onClick={() => void submitNow()} loading={submit.isPending || flushing} disabled={anyBusy} title={anyBusy ? "Finish recording or saving first" : undefined}>Submit for review</Button>
            {anyBusy && <span className="text-sm text-muted">Finish recording or saving first.</span>}
          </div>}
          {s.status === "submitted" || s.status === "evaluated" ? <Callout tone="info" title="Submitted for review">A person on the ops team reviews your answers and records the decision. You&apos;ll get a notification.</Callout> : null}
          {result}
        </div>
      )}
    </>
  );
}
