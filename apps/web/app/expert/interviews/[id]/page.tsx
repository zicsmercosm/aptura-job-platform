"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Mic, Square, Upload } from "lucide-react";
import { use, useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Card, ErrorBox, PageHeader, Spinner, StatusBadge, Textarea } from "@/components/ui";
import { api, post, put } from "@/lib/api";

type Answer = { text?: string; transcript_source?: "typed" | "simulated"; audio_id?: string };
type S = { id: string; name: string; description: string; status: string; due_at: string | null; questions: { id: string; prompt: string; max_minutes: number }[];
  answers: Record<string, Answer>; outcome: string | null; feedback: string | null };

function QuestionCard({ s, q, i, editable, onBusy }: { s: S; q: S["questions"][number]; i: number; editable: boolean; onBusy: (id: string, busy: boolean) => void }) {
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
  const saveText = useMutation({ mutationFn: () => put<S>(`/me/interviews/${s.id}/answers/${q.id}`, { text }), onSuccess: (v) => { set(v); toast.success("Answer saved"); }, onError: (e) => toast.error((e as Error).message) });
  const upload = useMutation({
    mutationFn: (f: File) => { const fd = new FormData(); fd.append("file", f); return api<S>(`/me/interviews/${s.id}/answers/${q.id}/audio`, { method: "POST", form: fd }); },
    onSuccess: (v) => { set(v); toast.success("Recording saved"); }, onError: (e) => toast.error((e as Error).message),
  });
  const [acquiringMic, setAcquiringMic] = useState(false);  // a pending microphone request counts as busy: no submit meanwhile
  const busy = recording || acquiringMic || saveText.isPending || upload.isPending;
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
      const ownTimer = setTimeout(() => r.state === "recording" && r.stop(), q.max_minutes * 60_000);
      r.onstop = () => {
        // Release this recorder's own stream and timer, whatever the refs point at by now.
        clearTimeout(ownTimer);
        own.getTracks().forEach((t) => t.stop());
        if (stream.current === own) stream.current = null;
        if (tearingDown.current) return;
        setRecording(false);
        upload.mutate(new File(chunks, `answer-${q.id}.webm`, { type: "audio/webm" }));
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
      <p className="font-medium">Q{i + 1}. {q.prompt}</p>
      <p className="text-xs text-muted">Suggested length: up to {q.max_minutes} minutes.</p>
      {a.audio_id && <div className="space-y-1 text-sm"><audio controls src={`/api/v1/interview-audio/${a.audio_id}/download`} className="w-full" />
        {a.transcript_source === "simulated" && <p className="rounded-md bg-warning-soft p-2 text-xs">{a.text} <Badge tone="warning">Simulated</Badge></p>}</div>}
      {editable ? (
        <>
          <Textarea rows={4} placeholder="Type your answer (always an option)" value={text} onChange={(e) => setText(e.target.value)} />
          <div className="flex flex-wrap gap-2">
            <Button size="sm" disabled={!text.trim()} loading={saveText.isPending} onClick={() => saveText.mutate()}>Save written answer</Button>
            <Button size="sm" variant="secondary" onClick={toggle} loading={upload.isPending}>{recording ? <><Square className="size-4" /> Stop</> : <><Mic className="size-4" /> Record</>}</Button>
            <Button size="sm" variant="ghost" onClick={() => fileRef.current?.click()}><Upload className="size-4" /> Upload recording</Button>
            <input ref={fileRef} type="file" hidden accept=".webm,.wav,.mp3,.m4a,.ogg" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
          </div>
        </>
      ) : a.transcript_source === "typed" && <p className="whitespace-pre-wrap rounded-lg bg-surface-2 p-3 text-sm">{a.text}</p>}
    </Card>
  );
}

export default function Interview({ params }: { params: Promise<{ id: string }> }) {
  const { id } = use(params);
  const qc = useQueryClient();
  const q = useQuery({ queryKey: ["interview", id], queryFn: () => api<S>(`/me/interviews/${id}`) });
  const start = useMutation({ mutationFn: () => post<S>(`/me/interviews/${id}/start`), onSuccess: (v) => qc.setQueryData(["interview", id], v), onError: (e) => toast.error((e as Error).message) });
  const [busy, setBusy] = useState<Record<string, boolean>>({});
  const onBusy = useCallback((qid: string, b: boolean) => setBusy((m) => (m[qid] === b ? m : { ...m, [qid]: b })), []);
  const anyBusy = Object.values(busy).some(Boolean);
  const submit = useMutation({ mutationFn: () => post<S>(`/me/interviews/${id}/submit`), onSuccess: (v) => { qc.setQueryData(["interview", id], v); toast.success("Submitted for review"); }, onError: (e) => toast.error((e as Error).message) });
  if (q.isLoading) return <Spinner />;
  if (q.error || !q.data) return <ErrorBox error={q.error} />;
  const s = q.data;
  const editable = s.status === "in_progress";
  return (
    <>
      <PageHeader title={s.name} subtitle={<span className="flex items-center gap-2"><StatusBadge status={s.status} />{s.due_at && `Due ${new Date(s.due_at).toLocaleString()}`}</span>} />
      <Card className="mb-4 space-y-2 text-sm">
        {s.description && <p>{s.description}</p>}
        <p className="text-muted">A person reviews every interview and makes the decision. Written answers may be summarised by an AI model to help the reviewer. Recordings are listened to by people only: we don&apos;t analyse your voice, accent or tone. Speech-to-text isn&apos;t enabled here, so if you record, also type your answer if you want it considered in writing.</p>
        <a className="text-primary hover:underline" href="/expert/support?category=assessment_adjustment">Need an adjustment?</a>
      </Card>
      {s.status === "invited" ? <Button onClick={() => start.mutate()} loading={start.isPending}>Start interview</Button> : (
        <div className="space-y-4">
          {s.questions.map((qq, i) => <QuestionCard key={qq.id} s={s} q={qq} i={i} editable={editable} onBusy={onBusy} />)}
          {editable && <Button onClick={() => submit.mutate()} loading={submit.isPending} disabled={anyBusy} title={anyBusy ? "Finish recording or saving first" : undefined}>Submit for review</Button>}
          {s.status === "decided" && <Card><p className="font-semibold">Result: <StatusBadge status={s.outcome ?? ""} /></p>{s.feedback && <p className="mt-1 text-sm">{s.feedback}</p>}</Card>}
        </div>
      )}
    </>
  );
}
