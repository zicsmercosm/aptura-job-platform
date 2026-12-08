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
import { Bot, Captions as CaptionsIcon, CaptionsOff, CheckCircle2, Circle, Clock, Mic, MicOff, PhoneOff, RefreshCw, User, Video, VideoOff, Volume2, Wifi, WifiOff } from "lucide-react";
import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useRef, useState } from "react";
import { toast } from "sonner";
import { Badge, Button, Callout, Card, Modal, SectionHeader, Select } from "@/components/ui";
import { ApiError, api, post } from "@/lib/api";
import { cn } from "@/lib/cn";
import { CleanupUnconfirmed, type DailyLike, type MicInfo, MicPreference, joinWithFallback, switchMic, teardownStillOwned } from "@/lib/live-mic";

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
type Client = { connect: (p: { url: string; token: string }) => Promise<unknown>; disconnect: () => Promise<void>; enableMic: (on: boolean) => void;
  updateMic: (id: string) => void; selectedMic?: { deviceId?: string; label?: string } };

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

type AiState = "speaking" | "thinking" | "listening";
const AI_LABEL: Record<AiState, string> = { speaking: "Speaking", thinking: "Considering your answer…", listening: "Listening" };

/** The AI interviewer's tile: a neutral mark and audio-driven bars. Never a face, an avatar or a synthetic person. */
function InterviewerTile({ state, level }: { state: AiState; level: number }) {
  const bars = [0.45, 0.7, 1, 0.7, 0.45];
  const speaking = state === "speaking";
  return (
    <div className="relative flex aspect-video flex-col items-center justify-center gap-4 overflow-hidden rounded-xl border border-border bg-gradient-to-br from-surface-2 to-surface-3"
      data-testid="ai-tile">
      <div className="relative flex size-16 items-center justify-center rounded-full bg-primary/10 text-primary">
        {speaking && <motion.span aria-hidden className="absolute inset-0 rounded-full border-2 border-primary/40"
          animate={{ scale: 1 + Math.min(1, level * 3) * 0.35, opacity: 0.4 + Math.min(1, level * 3) * 0.5 }} transition={{ type: "spring", stiffness: 300, damping: 20 }} />}
        <Bot className="size-8" aria-hidden />
      </div>
      <div className="flex h-8 items-center gap-1" aria-hidden data-testid="ai-speaking">
        {bars.map((w, i) => (
          <motion.span key={i} className={cn("w-1.5 rounded-full", speaking ? "bg-primary" : state === "thinking" ? "bg-info/60" : "bg-border-strong")}
            animate={{ height: speaking ? 6 + Math.min(1, level * 3 + 0.25) * 26 * w : state === "thinking" ? [6, 12, 6] : 6 }}
            transition={state === "thinking" ? { duration: 1.1, repeat: Infinity, delay: i * 0.12 } : { type: "spring", stiffness: 420, damping: 22 }} />
        ))}
      </div>
      <span className="absolute bottom-2 left-2 flex items-center gap-1.5 rounded-md bg-black/55 px-2 py-0.5 text-xs font-medium text-white">
        AI interviewer<span className="text-white/75" aria-live="polite" data-testid="ai-state">· {AI_LABEL[state]}</span>
      </span>
    </div>
  );
}

/** The candidate's own tile. The camera is a local preview only: a separate browser stream that never joins the call. */
function SelfTile({ camera, camId, level, muted, micLabel, onCameraError }: { camera: boolean; camId: string | null; level: number; muted: boolean;
  micLabel?: string | null; onCameraError: () => void }) {
  const video = useRef<HTMLVideoElement>(null);
  useEffect(() => {
    if (!camera) return;
    let stream: MediaStream | null = null, gone = false;
    navigator.mediaDevices?.getUserMedia({ video: camId ? { deviceId: { exact: camId } } : true }).then((st) => {
      if (gone) { st.getTracks().forEach((t) => t.stop()); return; }
      stream = st;
      if (video.current) video.current.srcObject = st;
    }).catch(() => { if (!gone) onCameraError(); });
    return () => { gone = true; stream?.getTracks().forEach((t) => t.stop()); };
  }, [camera, camId]); // eslint-disable-line react-hooks/exhaustive-deps
  const talking = !muted && level > 0.04;
  return (
    <div className={cn("relative aspect-video overflow-hidden rounded-xl border bg-surface-3 transition-colors", talking ? "border-success" : "border-border")} data-testid="self-tile">
      {camera ? <video ref={video} autoPlay muted playsInline className="size-full -scale-x-100 object-cover" aria-label="Your camera preview (only you see this)" />
        : <div className="flex size-full items-center justify-center"><div className="flex size-16 items-center justify-center rounded-full bg-surface-2 text-muted"><User className="size-8" aria-hidden /></div></div>}
      <span className="absolute bottom-2 left-2 flex items-center gap-1.5 rounded-md bg-black/55 px-2 py-0.5 text-xs font-medium text-white">
        {muted ? <MicOff className="size-3.5 text-red-300" aria-hidden /> : <Mic className="size-3.5" aria-hidden />}You
        <span className="ml-0.5 flex h-3 items-end gap-px" aria-hidden>{[0.4, 0.7, 1].map((w, i) => (
          <span key={i} className="w-0.5 rounded-full bg-white/90" style={{ height: `${muted ? 2 : Math.max(2, Math.min(12, level * 60 * w))}px` }} />))}</span>
      </span>
      {micLabel && <span className="absolute left-2 top-2 max-w-[70%] truncate rounded-md bg-black/55 px-1.5 py-0.5 text-[11px] text-white" data-testid="active-mic">Mic: {micLabel}</span>}
      {camera && <span className="absolute right-2 top-2 rounded-md bg-black/55 px-1.5 py-0.5 text-[11px] text-white">Only you see this</span>}
    </div>
  );
}

export type DeviceChoice = { ok: boolean; micId: string | null; camera: boolean; camId: string | null };

/** A short tone through the speakers or headphones, made in the browser (no file, nothing sent anywhere). */
function playTestTone() {
  const ctx = new AudioContext();
  const osc = ctx.createOscillator(), gain = ctx.createGain();
  osc.frequency.value = 660;
  gain.gain.setValueAtTime(0.0001, ctx.currentTime);
  gain.gain.exponentialRampToValueAtTime(0.2, ctx.currentTime + 0.05);
  gain.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + 0.8);
  osc.connect(gain).connect(ctx.destination);
  osc.start();
  osc.stop(ctx.currentTime + 0.85);
  osc.onended = () => void ctx.close();
}

function CheckRow({ ok, label, detail }: { ok: boolean | null; label: string; detail?: string }) {
  return (
    <li className="flex items-start gap-2">
      {ok ? <CheckCircle2 className="mt-0.5 size-4 shrink-0 text-success" aria-hidden /> : <Circle className={cn("mt-0.5 size-4 shrink-0", ok === false ? "text-danger" : "text-muted")} aria-hidden />}
      <span><span className="font-medium">{label}</span>{detail && <span className="block text-xs text-muted">{detail}</span>}</span>
    </li>
  );
}

/**
 * Pre-call checks: microphone (required), speakers (optional test tone) and camera (optional, off by default).
 * Microphone and camera are asked for separately, so refusing or lacking a camera never blocks the microphone.
 * Everything here stays in the browser: the camera is only ever a local preview.
 */
function DeviceCheck({ onChange }: { onChange: (c: DeviceChoice) => void }) {
  const video = useRef<HTMLVideoElement>(null);
  const supported = typeof navigator !== "undefined" && !!navigator.mediaDevices?.getUserMedia;
  const [mics, setMics] = useState<MediaDeviceInfo[]>([]);
  const [cams, setCams] = useState<MediaDeviceInfo[]>([]);
  const [micId, setMicId] = useState<string | null>(null);
  const [camId, setCamId] = useState<string | null>(null);
  const [cam, setCam] = useState(false);
  const [micOk, setMicOk] = useState<boolean | null>(null);
  const [camError, setCamError] = useState<string | null>(null);
  const [level, setLevel] = useState(0);
  const [heard, setHeard] = useState(false);
  const [skipSound, setSkipSound] = useState(false);
  const [toneplayed, setTonePlayed] = useState(false);

  const listDevices = useCallback(async () => {
    const all = await navigator.mediaDevices.enumerateDevices().catch(() => [] as MediaDeviceInfo[]);
    setMics(all.filter((d) => d.kind === "audioinput" && d.deviceId));
    setCams(all.filter((d) => d.kind === "videoinput" && d.deviceId));
  }, []);

  // Microphone: level meter only, never recorded.
  useEffect(() => {
    if (!supported) { setMicOk(false); return; }
    setMicOk(null); // a newly chosen microphone is unchecked until it opens, even if the sound check was skipped
    let stream: MediaStream | null = null, ctx: AudioContext | null = null, raf = 0, gone = false;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: micId ? { deviceId: { exact: micId } } : true });
        if (gone) { stream.getTracks().forEach((t) => t.stop()); return; }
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
        setMicOk(true);
        void listDevices();
      } catch {
        if (!gone) setMicOk(false);
      }
    })();
    return () => { gone = true; cancelAnimationFrame(raf); stream?.getTracks().forEach((t) => t.stop()); void ctx?.close(); };
  }, [micId, supported, listDevices]);

  // Camera: optional, off until the candidate turns it on. A refusal only turns the preview off.
  useEffect(() => {
    if (!cam || !supported) return;
    let stream: MediaStream | null = null, gone = false;
    (async () => {
      try {
        stream = await navigator.mediaDevices.getUserMedia({ video: camId ? { deviceId: { exact: camId } } : true });
        if (gone) { stream.getTracks().forEach((t) => t.stop()); return; }
        if (video.current) video.current.srcObject = stream;
        setCamError(null);
        void listDevices();
      } catch {
        if (!gone) { setCamError("We couldn't use a camera. That's fine: the camera is optional and the interview works without it."); setCam(false); }
      }
    })();
    return () => { gone = true; stream?.getTracks().forEach((t) => t.stop()); };
  }, [cam, camId, supported, listDevices]);

  const ready = !!micOk && (heard || skipSound);
  useEffect(() => { onChange({ ok: ready, micId, camera: cam, camId }); }, [ready, micId, cam, camId]); // eslint-disable-line react-hooks/exhaustive-deps

  return (
    <Card className="space-y-4" data-testid="device-check">
      <SectionHeader title="Check your setup" description="Takes a few seconds. Nothing here is recorded or sent anywhere." />
      {!supported && <Callout tone="warning" title="This browser can't run a live interview">Use a recent Chrome, Edge, Firefox or Safari, or use the written format instead.</Callout>}
      <div className="grid gap-5 md:grid-cols-[minmax(0,280px)_1fr]">
        <div className="space-y-2">
          <div className="relative aspect-video overflow-hidden rounded-xl bg-surface-3">
            {cam ? <video ref={video} autoPlay muted playsInline className="size-full -scale-x-100 object-cover" aria-label="Your camera preview (only you see this)" data-testid="camera-preview" />
              : <div className="flex size-full flex-col items-center justify-center gap-1 text-sm text-muted"><VideoOff className="size-5" aria-hidden />Camera off</div>}
            <span className="absolute bottom-2 left-2 rounded-md bg-black/55 px-1.5 py-0.5 text-[11px] font-medium text-white">Only you see this</span>
          </div>
          <Button size="sm" variant="secondary" className="w-full" onClick={() => setCam((c) => !c)} aria-pressed={cam}>
            {cam ? <><VideoOff className="size-4" aria-hidden />Turn camera off</> : <><Video className="size-4" aria-hidden />Turn camera on (optional)</>}
          </Button>
          {cam && cams.length > 1 && <Select aria-label="Camera" value={camId ?? ""} onChange={(e) => setCamId(e.target.value || null)}>
            <option value="">Default camera</option>{cams.map((d, i) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>)}</Select>}
          {camError && <p className="text-xs text-muted" role="status">{camError}</p>}
        </div>
        <div className="space-y-4 text-sm">
          <ul className="space-y-2" aria-label="Setup checks">
            <CheckRow ok={micOk} label={micOk === false ? "Microphone not available" : micOk ? "Microphone allowed" : "Checking microphone…"}
              detail={micOk === false ? "Allow microphone access in your browser's address bar, then reload. Or use the written format." : undefined} />
            <CheckRow ok={micOk ? heard || null : null} label={heard ? "We can hear you" : "Say something to test your microphone"} />
            <CheckRow ok={toneplayed || null} label="Speakers or headphones" detail="Optional: play a short sound to check you can hear the interviewer." />
            <CheckRow ok={true} label={cam ? "Camera preview on" : "Camera off (optional)"} detail="Your camera is never sent to the interviewer, analysed or recorded." />
          </ul>
          {micOk && <div>
            <div className="h-2 overflow-hidden rounded-full bg-surface-3" role="meter" aria-label="Microphone level" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(level * 100)}>
              <motion.div className="h-full bg-success" animate={{ width: `${Math.min(100, level * 250)}%` }} transition={{ duration: 0.08 }} />
            </div>
          </div>}
          <div className="flex flex-wrap items-center gap-2">
            {mics.length > 1 && <Select aria-label="Microphone" className="max-w-xs" value={micId ?? ""} onChange={(e) => { setMicOk(null); setMicId(e.target.value || null); setHeard(false); }}>
              <option value="">Default microphone</option>{mics.map((d, i) => <option key={d.deviceId} value={d.deviceId}>{d.label || `Microphone ${i + 1}`}</option>)}</Select>}
            <Button size="sm" variant="ghost" onClick={() => { playTestTone(); setTonePlayed(true); }}><Volume2 className="size-4" aria-hidden />Play test sound</Button>
            {micOk && !heard && !skipSound && <Button size="sm" variant="ghost" onClick={() => setSkipSound(true)}>Skip the sound check</Button>}
          </div>
          <p className="text-xs text-muted">Use headphones if you can, so the interviewer doesn&apos;t hear itself, and a quiet room.</p>
        </div>
      </div>
    </Card>
  );
}

type Line = { key: string; who: string; text: string; uncertain?: boolean; live?: boolean };
function Captions({ lines, className }: { lines: Line[]; className?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const follow = useRef(true); // false while the reader has scrolled up to re-read; back at the bottom, it follows again
  const last = lines.at(-1);
  // Follow new lines and any line that grows in place (same key, longer text): a saved answer can grow under the same
  // seq, and the candidate's and the interviewer's live lines can both be showing, and either can grow.
  const liveText = lines.filter((l) => l.live).map((l) => l.text).join("\u0000");
  useEffect(() => { if (follow.current && box.current) box.current.scrollTop = box.current.scrollHeight; }, [lines.length, last?.key, last?.text, liveText]);
  return (
    <div ref={box} onScroll={(e) => { const el = e.currentTarget; follow.current = el.scrollHeight - el.scrollTop - el.clientHeight < 24; }}
      className={cn("max-h-72 space-y-2 overflow-y-auto rounded-lg bg-surface-2 p-3 text-sm", className)} aria-label="Live captions" role="log" aria-live="polite" data-testid="live-captions">
      {lines.length === 0 && <p className="text-muted">Captions appear here.</p>}
      <AnimatePresence initial={false}>
        {lines.map((l) => (
          <motion.p key={l.key} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} className={l.live ? "text-muted" : undefined}
            data-testid={l.live ? "live-caption" : undefined}>
            <span className={cn("font-medium", l.who === "You" ? "text-primary" : "")}>{l.who}: </span>{l.text}
            {l.uncertain && <Badge tone="warning" className="ml-1.5">Unclear audio</Badge>}
            {l.live && <span className="sr-only"> (live, not yet saved)</span>}
          </motion.p>
        ))}
      </AnimatePresence>
    </div>
  );
}

export function LiveInterview({ id, onWritten, decided = false, declarations = [], declarationsReady = true, durationMinutes = null }: {
  id: string; onWritten: () => void; decided?: boolean; declarations?: string[]; declarationsReady?: boolean;
  /** Scheduled length including any extension, for the elapsed-time bar. The countdown itself is always the server's. */
  durationMinutes?: number | null;
}) {
  const qc = useQueryClient();
  const [conn, setConn] = useState<Conn>("idle");
  const live = useQuery({ queryKey: ["interview-live", id], queryFn: () => api<LiveState>(`/me/interviews/${id}/live`),
    refetchInterval: conn === "idle" ? 15_000 : 3_000 });
  const [consent, setConsent] = useState(false);
  const [devices, setDevices] = useState<DeviceChoice>({ ok: false, micId: null, camera: false, camId: null });
  const [camera, setCamera] = useState(false); // in-call self-view; starts as chosen in the check (off by default)
  const [showCaptions, setShowCaptions] = useState(true);
  const [thinking, setThinking] = useState(false);
  const [micLevel, setMicLevel] = useState(0);
  // The candidate's own words as the call hears them, shown until the saved transcript has them.
  const [userCaption, setUserCaption] = useState<{ text: string; final: boolean } | null>(null);
  const thinkingTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [muted, setMuted] = useState(false);
  const [speaking, setSpeaking] = useState(false);
  const [level, setLevel] = useState(0);
  const [question, setQuestion] = useState<{ text: string; n: number; total: number } | null>(null);
  const [warning, setWarning] = useState(false);
  // The microphone the call actually uses, as Daily reports it, and whether it differs from the one chosen in the check.
  const [activeMic, setActiveMic] = useState<{ deviceId?: string; label?: string } | null>(null);
  // The interviewer's latest words from the call itself, shown until the saved transcript catches up.
  const [liveCaption, setLiveCaption] = useState<string | null>(null);
  const client = useRef<Client | null>(null);
  // The Daily transport of the current connection; its call object is used to switch microphones with error handling.
  const transport = useRef<DailyLike | null>(null);
  const micPref = useRef(new MicPreference()); // default input after a failed join, until the candidate switches back
  // Bumped when a connection attempt starts and when the page leaves or ends the call: a late failure of an older
  // attempt can't start a new connection.
  const session = useRef(0);
  const mutedRef = useRef(false); // survives reconnects: a muted candidate stays muted in the new connection
  const generation = useRef(0); // bumped on every teardown; a connection from an older generation is discarded
  const audio = useRef<HTMLAudioElement>(null);
  const wanted = useRef(false); // true while the candidate means to be in the call (so a drop is a reconnect, not an end)
  const s = live.data;
  const remaining = useRemaining(s?.deadline_at ?? null, s?.server_now ?? null);
  const ended = !!s && (s.status !== "in_progress" && s.status !== "invited" || s.room?.status === "ended");

  /** Resolves false when the previous client's disconnect failed (it may still hold the microphone). */
  const teardown = useCallback(async (): Promise<boolean> => {
    generation.current += 1;
    wanted.current = false;
    const c = client.current;
    client.current = null;
    transport.current = null;
    setActiveMic(null); // a new connection reports its own input before the tile or the mismatch warning show it
    if (!c) return true;
    return c.disconnect().then(() => true, () => false);
  }, []);
  /** Leave the call for good (page left, interview ended): also cancels any connection attempt still in progress. */
  const stop = useCallback(async () => { session.current += 1; await teardown(); }, [teardown]);
  useEffect(() => () => { void stop(); }, [stop]);

  const connect = useCallback(async (j: Join, startedIn: number) => {
    if (session.current !== startedIn) return; // the page left or ended the call while the join request was pending
    if (j.transport === "fixture") { setConn("connected"); return; } // scripted, labelled test transport: no media at all
    // The chosen microphone is pinned as the audio source. If Daily can't join with it (unplugged, in use), join once
    // more with the default input, and keep using the default on later reconnects (saying so) until the candidate
    // switches back successfully, so a missing device can't lock the candidate out of an attempt whose clock is running.
    const mine = ++session.current;
    const chosen = micPref.current.forJoin(devices.micId);
    if (devices.micId && !chosen) toast.info("Reconnecting with your default microphone. Check the level on your tile.");
    const owned = () => session.current === mine;
    await joinWithFallback(chosen, (mic) => joinWith(j, mic, owned), () => {
      micPref.current.fellBack();
      toast.warning("The microphone you chose isn't available, so your default microphone is used. Check the level on your tile.");
    }, owned);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [devices.micId]);
  const joinWith = async (j: Join, mic: string | null, owned: () => boolean) => {
    // Leaving while the previous client disconnects cancels this attempt before any new client exists.
    if (!(await teardownStillOwned(teardown, owned))) return;
    const gen = generation.current;
    const [{ PipecatClient }, { DailyTransport }] = await Promise.all([import("@pipecat-ai/client-js"), import("@pipecat-ai/daily-transport")]);
    if (gen !== generation.current || !owned()) return; // ended or replaced while the library loaded
    wanted.current = true;
    const current = () => gen === generation.current;
    const dt = new DailyTransport(mic ? { audioSource: mic } : {});
    transport.current = dt as unknown as DailyLike;
    const c = new PipecatClient({
      // The chosen microphone is the call's audio source from the start, so audio never goes out from the default
      // input first and then switches.
      transport: dt, enableMic: !mutedRef.current, enableCam: false,
      callbacks: {
        onMicUpdated: (m: { deviceId?: string; label?: string }) => { if (current() && m?.deviceId) setActiveMic(m); },
        onTransportStateChanged: (st: string) => {
          if (!current()) return;
          if (st === "ready" || st === "connected") setConn("connected");
          else if (st === "connecting" || st === "authenticating" || st === "initializing") setConn((c0) => (c0 === "reconnecting" ? c0 : "connecting"));
        },
        onDisconnected: () => { if (current()) setConn(wanted.current ? "disconnected" : "ended"); },
        onBotStartedSpeaking: () => { setSpeaking(true); setThinking(false); },
        // Between the end of the candidate's turn and the interviewer's reply. Cleared if they keep talking, and after
        // a few seconds in any case (the interviewer may simply be waiting for more).
        onUserStoppedSpeaking: () => {
          if (!current()) return;
          setThinking(true);
          if (thinkingTimer.current) clearTimeout(thinkingTimer.current);
          thinkingTimer.current = setTimeout(() => setThinking(false), 6000);
        },
        onUserStartedSpeaking: () => { if (current()) setThinking(false); },
        onLocalAudioLevel: (v: number) => { if (current()) setMicLevel(v); },
        onUserTranscript: (d: { text?: string; final?: boolean }) => {
          if (current() && d?.text?.trim()) setUserCaption({ text: d.text.trim(), final: !!d.final });
        },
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
    if (current() && c.selectedMic?.deviceId) setActiveMic(c.selectedMic);
    if (!current()) await c.disconnect().catch(() => undefined); // torn down while connecting
  };
  useEffect(() => () => { if (thinkingTimer.current) clearTimeout(thinkingTimer.current); }, []);

  const join = useMutation({
    mutationFn: () => post<Join>(`/me/interviews/${id}/live/join`, { consent: true, declarations }),
    onMutate: () => session.current, // the attempt this request belongs to: leaving meanwhile cancels its connect
    onSuccess: async (j, _v, startedIn) => {
      await qc.invalidateQueries({ queryKey: ["interview", id] });
      await qc.invalidateQueries({ queryKey: ["interview-live", id] });
      try { await connect(j, startedIn ?? -1); } catch (e) {
        setConn("disconnected");
        if (e instanceof CleanupUnconfirmed) toast.error("The previous connection didn't close cleanly, so no new one was started. Reload the page to rejoin; your time limit is unchanged.");
        else toast.error("Couldn't connect to the interview room. Try reconnecting.");
      }
    },
    onError: (e) => {
      toast.error((e as Error).message);
      setConn((c) => (c === "reconnecting" ? "disconnected" : c)); // a failed rejoin offers Reconnect again
      if (e instanceof ApiError && (e.code === "interview_time_up" || e.code === "live_ended")) void qc.invalidateQueries({ queryKey: ["interview", id] });
    },
  });
  const end = useMutation({
    mutationFn: () => post<LiveState>(`/me/interviews/${id}/live/end`),
    onSuccess: async (v) => { qc.setQueryData(["interview-live", id], v); setConfirmEnd(false); await stop(); setConn("ended"); void qc.invalidateQueries({ queryKey: ["interview", id] }); },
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
    void stop().then(() => setConn((c) => (c === "idle" ? c : "ended")));
    void qc.invalidateQueries({ queryKey: ["interview", id] });
  }, [ended, stop, qc, id]);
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
  const lastSavedMine = [...transcriptLines].reverse().find((l) => l.who === "You")?.text.trim() ?? "";
  const realCall = conn === "connected" && s.room?.transport === "daily";
  const pendingCaption = realCall && liveCaption && !lastSaved.includes(liveCaption) ? liveCaption : null;
  const pendingMine = realCall && userCaption && !lastSavedMine.includes(userCaption.text) ? userCaption.text : null;
  const lines: Line[] = [...transcriptLines.slice(-40),
    ...(pendingMine ? [{ key: "live-you", who: "You", text: pendingMine, live: true }] : []),
    ...(pendingCaption ? [{ key: "live-ai", who: "Interviewer", text: pendingCaption, live: true }] : [])];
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
        <DeviceCheck onChange={setDevices} />
        <Card className="space-y-3">
          <label className="flex items-start gap-2 text-sm">
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={consent} onChange={(e) => setConsent(e.target.checked)} />
            <span>I understand this is an AI interviewer, that my speech is transcribed by Deepgram and processed by an AI model as described above, and that a person makes the decision.</span>
          </label>
          {!a.available && <Callout tone="warning">{a.reason ?? "Live interviews are unavailable right now."} You can use the written format instead.</Callout>}
          <div className="flex flex-wrap items-center gap-2">
            <Button onClick={() => { setCamera(devices.camera); join.mutate(); }} loading={join.isPending} disabled={!consent || !declarationsReady || !a.available || (!devices.ok && a.transport !== "fixture")}>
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

  const aiState: AiState = speaking ? "speaking" : thinking ? "thinking" : "listening";
  const totalMs = durationMinutes ? durationMinutes * 60_000 : null;
  const elapsedPct = totalMs && remaining !== null ? Math.min(100, Math.max(0, 100 * (1 - remaining / Math.max(totalMs, remaining)))) : null;
  // Switch on the transport's Daily call object and report the outcome (lib/live-mic.ts).
  const useChosenMic = () => {
    const c = client.current, want = devices.micId;
    if (!c || !want) return;
    void switchMic(transport.current, want, {
      isCurrent: () => client.current === c, onActive: setActiveMic,
      onFail: () => toast.warning("Couldn't switch to the microphone you chose. Check it is plugged in, or carry on with the one shown on your tile."),
    }).then((r) => { if (r === "switched") micPref.current.switched(); }); // an acknowledged choice holds on reconnects
  };
  const toggleMute = () => { const m = !muted; mutedRef.current = m; setMuted(m); client.current?.enableMic(!m); };
  return (
    <div className="space-y-4" data-testid="live-call">
      <audio ref={audio} autoPlay />
      {s.room?.ending && <Callout tone="info" role="status" title="The interview is ending">The interviewer is closing the call and saving your last answer.</Callout>}
      <div className={cn("sticky top-16 z-10 space-y-2 rounded-xl border px-3 py-2 text-sm shadow-card backdrop-blur",
        warning ? "border-danger/50 bg-danger-soft/95" : "border-border bg-surface/95")} data-testid="interview-countdown">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <span className="flex items-center gap-2"><span className="size-2 animate-pulse rounded-full bg-danger" aria-hidden /><span className="font-medium">Live AI interview</span></span>
          {question && <span className="flex items-center gap-1.5 text-xs text-muted" data-testid="question-progress">
            <span className="sr-only">Question {question.n} of {question.total}</span>
            {Array.from({ length: question.total }, (_, i) => (
              <span key={i} aria-hidden className={cn("h-1.5 w-6 rounded-full", i + 1 < question.n ? "bg-primary" : i + 1 === question.n ? "bg-primary/60" : "bg-surface-3")} />))}
            <span aria-hidden className="ml-1">Q{question.n}/{question.total}</span>
          </span>}
          <span className="flex items-center gap-3">
            <span className="flex items-center gap-1.5"><Clock className="size-4" aria-hidden /><span className="sr-only">Time left</span>
              <span className={cn("tnum text-base font-semibold", warning && "text-danger")} aria-hidden>{mm}:{String(ss).padStart(2, "0")}</span></span>
            <span className="sr-only" aria-live="assertive">{warning ? "One minute left" : ""}</span>
            <span className="flex items-center gap-1.5 text-xs" aria-live="polite" data-testid="connection-state">
              {conn === "connected" ? <><Wifi className="size-4 text-success" aria-hidden />Connected</> : conn === "disconnected" ? <><WifiOff className="size-4 text-danger" aria-hidden />Connection lost</> : <><RefreshCw className="size-4 animate-spin" aria-hidden />{conn === "reconnecting" ? "Reconnecting…" : "Connecting…"}</>}
            </span>
          </span>
        </div>
        {elapsedPct !== null && <div className="h-1 overflow-hidden rounded-full bg-surface-3" role="progressbar" aria-label="Time used" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(elapsedPct)}>
          <div className={cn("h-full transition-[width] duration-500", warning ? "bg-danger" : "bg-primary")} style={{ width: `${elapsedPct}%` }} /></div>}
      </div>
      {conn === "disconnected" && (
        <Callout tone="warning" title="You were disconnected" action={<Button size="sm" onClick={reconnect} loading={join.isPending}>Reconnect</Button>}>
          The timer is still running. Reconnect to continue; the interviewer waits a short while for you.
        </Callout>
      )}
      <div className={cn("grid gap-4", showCaptions && "lg:grid-cols-[minmax(0,1fr)_340px]")}>
        <div className="space-y-3">
          <div className="grid gap-3 sm:grid-cols-2">
            <InterviewerTile state={aiState} level={level} />
            <SelfTile camera={camera} camId={devices.camId} level={micLevel} muted={muted} micLabel={activeMic?.label || null}
              onCameraError={() => { setCamera(false); toast.info("Camera unavailable. The interview continues without it."); }} />
          </div>
          {question && <div className="rounded-xl border border-border bg-surface p-3" data-testid="current-question">
            <p className="text-xs text-muted">Question {question.n} of {question.total}</p><p className="font-medium">{question.text}</p></div>}
          {!!devices.micId && !!activeMic?.deviceId && activeMic.deviceId !== devices.micId && (
            <div data-testid="mic-mismatch"><Callout tone="warning" title="A different microphone is in use"
              action={<Button size="sm" variant="ghost" onClick={useChosenMic}>Use the one I chose</Button>}>
              The call is using {activeMic.label || "another microphone"}, not the one you chose in the setup check.
            </Callout></div>)}
          {muted && <p className="text-sm text-warning" role="status">You&apos;re muted. The interviewer can&apos;t hear you.</p>}
          <div className="flex flex-wrap items-center justify-center gap-2 rounded-xl border border-border bg-surface-2 p-2" role="toolbar" aria-label="Call controls">
            <Button size="sm" variant={muted ? "danger" : "secondary"} aria-pressed={muted} onClick={toggleMute}>
              {muted ? <><MicOff className="size-4" aria-hidden />Unmute</> : <><Mic className="size-4" aria-hidden />Mute</>}
            </Button>
            <Button size="sm" variant="secondary" aria-pressed={camera} onClick={() => setCamera((c) => !c)}>
              {camera ? <><VideoOff className="size-4" aria-hidden />Camera off</> : <><Video className="size-4" aria-hidden />Camera on</>}
            </Button>
            <Button size="sm" variant="secondary" aria-pressed={showCaptions} onClick={() => setShowCaptions((c) => !c)}>
              {showCaptions ? <><CaptionsOff className="size-4" aria-hidden />Hide captions</> : <><CaptionsIcon className="size-4" aria-hidden />Show captions</>}
            </Button>
            <Button size="sm" variant="danger" onClick={() => setConfirmEnd(true)}><PhoneOff className="size-4" aria-hidden />End interview</Button>
          </div>
          <p className="flex items-center justify-center gap-2 text-xs text-muted"><CheckCircle2 className="size-3.5" aria-hidden />Answer out loud. Your answers are saved as you go. Ask the interviewer to repeat a question at any time. Your camera is never sent or recorded.</p>
        </div>
        {showCaptions && <Card className="flex flex-col gap-2 p-3">
          <h2 className="text-sm font-semibold">Captions</h2>
          <Captions lines={lines} className="max-h-[26rem] min-h-40 flex-1" />
        </Card>}
      </div>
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
