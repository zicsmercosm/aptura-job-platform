"use client";
/**
 * Live AI interview (experimental): device check, disclosure and consent, then a real-time voice call with the AI
 * interviewer over Daily (Pipecat client). FastAPI owns everything that matters: who may join, the room, the
 * short-lived token and the deadline. The browser never sees a provider API key, only a room-scoped meeting token.
 *
 * The camera preview is local only: video is never sent to the call, so no camera frame can reach a model.
 * Audio is not recorded. Captions come from the interviewer's own messages and, as the source of truth, from the
 * transcript the server saved.
 */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Clock, Mic, MicOff, PhoneOff, RefreshCw, Video, VideoOff, Wifi, WifiOff } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, Modal } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { cn } from "@/lib/cn";

type Segment = { seq: number; speaker: "interviewer" | "candidate" | "system"; kind: string; question_id: string | null; text: string;
  uncertain: boolean; interrupted: boolean; at: string | null };
type LiveState = {
  format: "live" | "async"; mode: "live" | "written" | null; status: string;
  availability: { available: boolean; transport: "daily" | "fixture" | null; reason: string | null; busy?: boolean };
  disclosure: string; deadline_at: string | null; server_now: string;
  room: { status: string; end_reason: string | null; transport: string; ending?: boolean } | null; transcript: Segment[];
};
type Join = { room_url: string; token: string; transport: "daily" | "fixture"; deadline_at: string; server_now: string };
type Conn = "idle" | "connecting" | "connected" | "reconnecting" | "disconnected" | "ended";
// Minimal surface of the Pipecat client this page uses (the library is loaded on demand, only for a live call).
type Client = { connect: (p: { url: string; token: string }) => Promise<unknown>; disconnect: () => Promise<void>; enableMic: (on: boolean) => void };

const END_TEXT: Record<string, string> = {
  completed: "The interview is complete.", deadline: "Time ran out.", candidate_ended: "You ended the interview.",
  room_closed: "The call closed.", no_show: "The interview wasn't joined in time.", abandoned: "The interview wasn't joined in time.",
};
const TECHNICAL = new Set(["provider_failure", "agent_lost", "agent_error", "room_error", "agent_shutdown", "hard_stop",
  "answer_save_failed", "end_unconfirmed"]);

/** Server-anchored remaining time, re-anchored whenever the server sends a new deadline (ops can add time). */
function useRemaining(deadline: string | null, serverNow: string | null) {
  const offset = useRef(0);
  useEffect(() => { if (serverNow) offset.current = new Date(serverNow).getTime() - Date.now(); }, [serverNow]);
  const calc = useCallback(() => (deadline ? Math.max(0, new Date(deadline).getTime() - (Date.now() + offset.current)) : null), [deadline]);
  const [ms, setMs] = useState<number | null>(calc);
  useEffect(() => { setMs(calc()); const t = setInterval(() => setMs(calc()), 500); return () => clearInterval(t); }, [calc]);
  return ms;
}

/** Animated "the interviewer is speaking" bars, driven by the interviewer's audio level. Never a face or an avatar. */
function SpeakingIndicator({ speaking, level }: { speaking: boolean; level: number }) {
  const bars = [0.55, 0.85, 1, 0.85, 0.55];
  return (
    <div className="flex items-center gap-3" data-testid="ai-speaking">
      <div className="flex h-10 items-center gap-1" aria-hidden>
        {bars.map((w, i) => (
          <motion.span key={i} className={cn("w-1.5 rounded-full", speaking ? "bg-primary" : "bg-border-strong")}
            animate={{ height: speaking ? 8 + Math.min(1, level * 3 + 0.25) * 32 * w : 6 }}
            transition={{ type: "spring", stiffness: 420, damping: 22 }} />
        ))}
      </div>
      <span className="text-sm font-medium" aria-live="polite">{speaking ? "AI interviewer is speaking" : "Listening"}</span>
    </div>
  );
}

/** Local-only camera preview and microphone level. Nothing here leaves the browser. */
function DeviceCheck({ onReady }: { onReady: (ok: boolean) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const [cam, setCam] = useState(true);
  const [level, setLevel] = useState(0);
  const [error, setError] = useState<string | null>(null);
  const [heard, setHeard] = useState(false);
  useEffect(() => {
    let stream: MediaStream | null = null;
    let ctx: AudioContext | null = null;
    let raf = 0;
    let gone = false;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: cam });
        if (gone) { stream.getTracks().forEach((t) => t.stop()); return; }
        if (video.current && cam) video.current.srcObject = stream;
        ctx = new AudioContext();
        const an = ctx.createAnalyser();
        an.fftSize = 512;
        ctx.createMediaStreamSource(stream).connect(an);
        const buf = new Uint8Array(an.fftSize);
        const tick = () => {
          an.getByteTimeDomainData(buf);
          let peak = 0;
          for (const v of buf) peak = Math.max(peak, Math.abs(v - 128) / 128);
          setLevel(peak);
          if (peak > 0.08) setHeard(true);
          raf = requestAnimationFrame(tick);
        };
        tick();
        setError(null);
        onReady(true);
      } catch {
        setError("We couldn't use your microphone. Allow microphone access in your browser, or use the written format instead.");
        onReady(false);
      }
    })();
    return () => { gone = true; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()); void ctx?.close(); };
  }, [cam]); // eslint-disable-line react-hooks/exhaustive-deps
  return (
    <Card className="space-y-3" data-testid="device-check">
      <h2 className="font-semibold">Check your microphone</h2>
      <div className="grid gap-4 sm:grid-cols-[minmax(0,240px)_1fr]">
        <div className="relative aspect-video overflow-hidden rounded-lg bg-surface-3">
          {cam ? <video ref={video} autoPlay muted playsInline className="size-full -scale-x-100 object-cover" aria-label="Your camera preview (only you see this)" />
            : <div className="flex size-full items-center justify-center text-sm text-muted">Camera off</div>}
        </div>
        <div className="space-y-3 text-sm">
          <div>
            <p className="mb-1 flex items-center gap-2"><Mic className="size-4" aria-hidden />Say something to test your microphone</p>
            <div className="h-2 overflow-hidden rounded-full bg-surface-3" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
              <motion.div className="h-full bg-success" animate={{ width: `${Math.min(100, level * 250)}%` }} transition={{ duration: 0.08 }} />
            </div>
            <p className="mt-1 text-xs text-muted" aria-live="polite">{heard ? "We can hear you." : "Waiting for sound…"}</p>
          </div>
          <Button size="sm" variant="ghost" onClick={() => setCam((c) => !c)}>{cam ? <><VideoOff className="size-4" aria-hidden />Turn camera preview off</> : <><Video className="size-4" aria-hidden />Turn camera preview on</>}</Button>
          <p className="text-xs text-muted">The camera is optional and only shown to you. It is never sent to the interviewer or recorded. Use headphones if you can, so the interviewer doesn&apos;t hear itself.</p>
          {error && <Callout tone="warning">{error}</Callout>}
        </div>
      </div>
    </Card>
  );
}

function Captions({ lines }: { lines: { key: string; who: string; text: string; uncertain?: boolean }[] }) {
  const end = useRef<HTMLDivElement>(null);
  useEffect(() => { end.current?.scrollIntoView({ block: "nearest" }); }, [lines.length]);
  return (
    <div className="max-h-72 space-y-2 overflow-y-auto rounded-lg bg-surface-2 p-3 text-sm" aria-label="Live captions" role="log" aria-live="polite" data-testid="live-captions">
      {lines.length === 0 && <p className="text-muted">Captions appear here.</p>}
      <AnimatePresence initial={false}>
        {lines.map((l) => (
          <motion.p key={l.key} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }}>
            <span className={cn("font-medium", l.who === "You" ? "text-primary" : "")}>{l.who}: </span>{l.text}
            {l.uncertain && <Badge tone="warning" className="ml-1.5">Unclear audio</Badge>}
          </motion.p>
        ))}
      </AnimatePresence>
      <div ref={end} />
    </div>
  );
}

export function LiveInterview({ id, onWritten, decided = false, declarations = [], declarationsReady = true }: {
  id: string; onWritten: () => void; decided?: boolean; declarations?: string[]; declarationsReady?: boolean;
}) {
  const qc = useQueryClient();
  const [conn, setConn] = useState<Conn>("idle");
  const live = useQuery({ queryKey: ["interview-live", id], queryFn: () => api<LiveState>(`/me/interviews/${id}/live`),
    refetchInterval: conn === "idle" ? 15_000 : 3_000 });
  const [consent, setConsent] = useState(false);
  const [devicesOk, setDevicesOk] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [level, setLevel] = useState(0);
  const [question, setQuestion] = useState<{ text: string; n: number; total: number } | null>(null);
  const [warning, setWarning] = useState(false);
  // The interviewer's latest words from the call itself, shown until the saved transcript catches up.
  const [liveCaption, setLiveCaption] = useState<string | null>(null);
  const client = useRef<Client | null>(null);
  const mutedRef = useRef(false); // survives reconnects: a muted candidate stays muted in the new connection
  const generation = useRef(0); // bumped on every teardown; a connection from an older generation is discarded
  const audio = useRef<HTMLAudioElement>(null);
  const wanted = useRef(false); // true while the candidate means to be in the call (so a drop is a reconnect, not an end)
  const s = live.data;
  const remaining = useRemaining(s?.deadline_at ?? null, s?.server_now ?? null);
  const ended = !!s && (s.status !== "in_progress" && s.status !== "invited" || s.room?.status === "ended");

  const teardown = useCallback(async () => {
    generation.current += 1;
    wanted.current = false;
    const c = client.current;
    client.current = null;
    if (c) await c.disconnect().catch(() => undefined);
  }, []);
  useEffect(() => () => { void teardown(); }, [teardown]);

  const connect = useCallback(async (j: Join) => {
    if (j.transport === "fixture") { setConn("connected"); return; } // scripted, labelled test transport: no media at all
    await teardown();
    const gen = generation.current;
    const [{ PipecatClient }, { DailyTransport }] = await Promise.all([import("@pipecat-ai/client-js"), import("@pipecat-ai/daily-transport")]);
    if (gen !== generation.current) return; // ended or replaced while the library loaded
    wanted.current = true;
    const current = () => gen === generation.current;
    const c = new PipecatClient({
      transport: new DailyTransport(), enableMic: !mutedRef.current, enableCam: false,
      callbacks: {
        onTransportStateChanged: (st: string) => {
          if (!current()) return;
          if (st === "ready" || st === "connected") setConn("connected");
          else if (st === "connecting" || st === "authenticating" || st === "initializing") setConn((c0) => (c0 === "reconnecting" ? c0 : "connecting"));
        },
        onDisconnected: () => { if (current()) setConn(wanted.current ? "disconnected" : "ended"); },
        onBotStartedSpeaking: () => setSpeaking(true),
        onBotStoppedSpeaking: () => { setSpeaking(false); setLevel(0); },
        onClientBotAudioLevel: (v: number) => setLevel(v),
        onTrackStarted: (track: MediaStreamTrack, p?: { local?: boolean }) => {
          // The interviewer's voice: play it (the Join click counts as the user gesture browsers need for audio).
          if (track.kind === "audio" && p && !p.local && audio.current) {
            audio.current.srcObject = new MediaStream([track]);
            void audio.current.play().catch(() => toast.warning("Click anywhere on the page to hear the interviewer."));
          }
        },
        onBotOutput: (d: { text: string; spoken?: boolean; aggregated_by?: string }) => {
          if (!current() || !d.text?.trim() || d.aggregated_by === "word") return;
          setLiveCaption(d.text.trim());
        },
        onServerMessage: (m: { type?: string; question?: string | null; question_number?: number; question_total?: number }) => {
          if (m?.type === "interview_step" && m.question) setQuestion({ text: m.question, n: m.question_number ?? 1, total: m.question_total ?? 1 });
          if (m?.type === "time_warning") { setWarning(true); toast.warning("One minute left", { description: "The interviewer will close the interview at the time limit." }); }
          if (m?.type === "deadline_reached") void qc.invalidateQueries({ queryKey: ["interview-live", id] });
        },
      },
    }) as unknown as Client;
    client.current = c;
    setConn("connecting");
    await c.connect({ url: j.room_url, token: j.token });
    if (!current()) await c.disconnect().catch(() => undefined); // torn down while connecting
  }, [id, qc, teardown]);

  const join = useMutation({
    mutationFn: () => post<Join>(`/me/interviews/${id}/live/join`, { consent: true, declarations }),
    onSuccess: async (j) => {
      await qc.invalidateQueries({ queryKey: ["interview", id] });
      await qc.invalidateQueries({ queryKey: ["interview-live", id] });
      try { await connect(j); } catch { setConn("disconnected"); toast.error("Couldn't connect to the interview room. Try reconnecting."); }
    },
    onError: (e) => {
      toast.error((e as Error).message);
      setConn((c) => (c === "reconnecting" ? "disconnected" : c)); // a failed rejoin offers Reconnect again
      if (e instanceof ApiError && (e.code === "interview_time_up" || e.code === "live_ended")) void qc.invalidateQueries({ queryKey: ["interview", id] });
    },
  });
  const end = useMutation({
    mutationFn: () => post<LiveState>(`/me/interviews/${id}/live/end`),
    onSuccess: async (v) => { qc.setQueryData(["interview-live", id], v); setConfirmEnd(false); await teardown(); setConn("ended"); void qc.invalidateQueries({ queryKey: ["interview", id] }); },
    // The server may take a few seconds to save the last answer: the page shows "Finishing" until it reports ended.
    onError: (e) => toast.error((e as Error).message),
  });
  const written = useMutation({
    mutationFn: () => post(`/me/interviews/${id}/written`),
    onSuccess: async () => { await qc.invalidateQueries({ queryKey: ["interview", id] }); onWritten(); },
    onError: (e) => toast.error((e as Error).message),
  });

  // The server says it's over (deadline, completed, ended elsewhere): leave the call and show the outcome.
  useEffect(() => {
    if (!ended) return;
    void teardown().then(() => setConn((c) => (c === "idle" ? c : "ended")));
    void qc.invalidateQueries({ queryKey: ["interview", id] });
  }, [ended, teardown, qc, id]);
  useEffect(() => { if (remaining !== null && remaining <= 60_000 && remaining > 0) setWarning(true); }, [remaining]);
  // A dropped connection within the time limit: rejoin with a fresh token (the deadline never moves).
  const reconnect = () => { setConn("reconnecting"); join.mutate(); };

  if (!s) {
    if (live.isError) {
      return (
        <Callout tone="warning" title="The live interview couldn't load" action={<Button size="sm" onClick={() => void live.refetch()} loading={live.isFetching}>Try again</Button>}>
          {(live.error as Error)?.message ?? "Check your connection and try again."} The timer only starts when you join.
        </Callout>
      );
    }
    return <Card><p className="text-sm text-muted">Loading the live interview…</p></Card>;
  }
  // The saved transcript, in the order it happened, is what the captions show. During a call the interviewer's latest
  // words arrive faster from the call itself: shown on their own line until the transcript has them.
  const transcriptLines = s.transcript.filter((x) => x.speaker !== "system").map((x) => ({
    key: `s${x.seq}`, who: x.speaker === "candidate" ? "You" : "Interviewer", text: x.text, uncertain: x.uncertain }));
  const lastSaved = [...transcriptLines].reverse().find((l) => l.who === "Interviewer")?.text.trim() ?? "";
  const pendingCaption = conn === "connected" && s.room?.transport === "daily" && liveCaption && !lastSaved.includes(liveCaption) ? liveCaption : null;
  const lines = transcriptLines.slice(-40);
  const mm = remaining === null ? null : Math.floor(remaining / 60_000), ss = remaining === null ? null : Math.floor((remaining % 60_000) / 1000);

  if (ended) {
    const reason = s.room?.end_reason ?? "";
    return (
      <div className="space-y-4" data-testid="live-ended">
        {decided ? null : TECHNICAL.has(reason)
          ? <Callout tone="warning" title="The interview stopped because of a technical problem">This isn&apos;t counted as a fail. What you said was saved, and the ops team has been told. They can review it or cancel this attempt so it doesn&apos;t count.</Callout>
          : <Callout tone="info" title={END_TEXT[reason] ?? "The live interview has ended"}>What you said was saved as a transcript and sent for review. A person on the ops team reviews it and records the decision. You&apos;ll get a notification.</Callout>}
        {transcriptLines.length > 0 && <Card className="space-y-2"><h2 className="font-semibold">Transcript</h2><Captions lines={transcriptLines} /></Card>}
      </div>
    );
  }

  const inCall = conn === "connected" || conn === "connecting" || conn === "reconnecting";
  // While still in the call (e.g. the time limit), the call view stays, so its audio element keeps playing the
  // interviewer's closing line; the "Finishing" view is for after the candidate has left the call.
  if (s.room?.ending && !inCall) {
    return (
      <div data-testid="live-finishing">
        <Callout tone="info" title="Finishing your interview…" role="status">
          Saving your last answer and closing the call. This takes a few seconds.
        </Callout>
      </div>
    );
  }

  if (conn === "idle") {
    const a = s.availability;
    return (
      <div className="space-y-4" data-testid="live-setup">
        <Callout tone="info" title="Live AI interview">{s.disclosure}</Callout>
        {s.room && s.room.status !== "ended" && <Callout tone="warning" title="Your interview is in progress">The timer kept running. Join again to continue{remaining !== null ? ` (${mm}:${String(ss).padStart(2, "0")} left)` : ""}.</Callout>}
        <DeviceCheck onReady={setDevicesOk} />
        <Card className="space-y-3">
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I understand this is an AI interviewer, that my speech is transcribed by Deepgram and processed by an AI model as described above, and that a person makes the decision.</span>
          </label>
          {!a.available && <Callout tone="warning">{a.reason ?? "Live interviews are unavailable right now."} You can use the written format instead.</Callout>}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => join.mutate()} loading={join.isPending} disabled={!consent || !declarationsReady || !a.available || (!devicesOk && a.transport !== "fixture")}>
              <Mic className="size-4" aria-hidden />{s.room ? "Rejoin live interview" : "Start live interview"}
            </Button>
            {!s.room && s.mode !== "live" && <Button variant="secondary" onClick={() => written.mutate()} loading={written.isPending}>Use the written format instead</Button>}
            {a.transport === "fixture" && <Badge tone="warning">Test mode: scripted transcript, no real call</Badge>}
          </div>
          {!s.room && <p className="text-xs text-muted">The timer starts when you join and keeps running if you leave or lose connection. The written format has the same questions and time limit.</p>}
        </Card>
      </div>
    );
  }

  return (
    <div className="space-y-4" data-testid="live-call">
      <audio ref={audio} autoPlay />
      {s.room?.ending && <Callout tone="info" role="status" title="The interview is ending">The interviewer is closing the call and saving your last answer.</Callout>}
      <div className={cn("sticky top-16 z-10 flex flex-wrap items-center justify-between gap-3 rounded-lg border px-3 py-2 text-sm shadow-card backdrop-blur",
        warning ? "border-danger/50 bg-danger-soft/95" : "border-border bg-surface/95")} data-testid="interview-countdown">
        <span className="flex items-center gap-2"><Clock className="size-4" aria-hidden />Time left
          <span className={cn("tnum text-base font-semibold", warning && "text-danger")} aria-hidden>{mm}:{String(ss).padStart(2, "0")}</span></span>
        <span className="sr-only" aria-live="assertive">{warning ? "One minute left" : ""}</span>
        <span className="flex items-center gap-1.5 text-xs" aria-live="polite">
          {conn === "connected" ? <><Wifi className="size-4 text-success" aria-hidden />Connected</> : conn === "disconnected" ? <><WifiOff className="size-4 text-danger" aria-hidden />Connection lost</> : <><RefreshCw className="size-4 animate-spin" aria-hidden />Connecting…</>}
        </span>
      </div>
      {conn === "disconnected" && (
        <Callout tone="warning" title="You were disconnected" action={<Button size="sm" onClick={reconnect} loading={join.isPending}>Reconnect</Button>}>
          The timer is still running. Reconnect to continue; the interviewer waits a short while for you.
        </Callout>
      )}
      <Card className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <SpeakingIndicator speaking={speaking} level={level} />
          <div className="flex gap-2">
            <Button size="sm" variant="secondary" aria-pressed={muted} onClick={() => { const m = !muted; mutedRef.current = m; setMuted(m); client.current?.enableMic(!m); }}>
              {muted ? <><MicOff className="size-4" aria-hidden />Unmute</> : <><Mic className="size-4" aria-hidden />Mute</>}
            </Button>
            <Button size="sm" variant="danger" onClick={() => setConfirmEnd(true)}><PhoneOff className="size-4" aria-hidden />End interview</Button>
          </div>
        </div>
        {muted && <p className="text-sm text-warning" role="status">You&apos;re muted. The interviewer can&apos;t hear you.</p>}
        {question && <div className="rounded-lg border border-border p-3" data-testid="current-question">
          <p className="text-xs text-muted">Question {question.n} of {question.total}</p><p className="font-medium">{question.text}</p></div>}
        <Captions lines={lines} />
        {pendingCaption && <p className="text-sm text-muted" data-testid="live-caption"><span className="font-medium">Interviewer (live): </span>{pendingCaption}</p>}
        <p className="flex items-center gap-2 text-xs text-muted"><CheckCircle2 className="size-3.5" aria-hidden />Answer out loud. Your answers are saved as you go. Ask the interviewer to repeat a question at any time.</p>
      </Card>
      <Modal open={confirmEnd} onClose={() => setConfirmEnd(false)} title="End the interview now?"
        description="What you've said so far is sent for review. You can't rejoin this attempt afterwards.">
        <div className="flex justify-end gap-2">
          <Button variant="ghost" onClick={() => setConfirmEnd(false)}>Keep going</Button>
          <Button variant="danger" loading={end.isPending} onClick={() => end.mutate()}>End interview</Button>
        </div>
      </Modal>
    </div>
  );
}
