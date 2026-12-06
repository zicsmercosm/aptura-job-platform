"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { put } from "@/lib/api";

export type DraftSaveState = { savedAt: string | null; saving: boolean; error: unknown; retry: () => void };

/**
 * Server-side draft autosave. Saves `value` a moment after it changes, but only once `dirty` is true (a user edit, or a
 * local copy holding edits the server hasn't acknowledged), so restoring a draft never writes it back over a newer one.
 * At most one save is in flight; edits made meanwhile are sent after it finishes, so an older snapshot can never
 * arrive last. A failed save is reported (and kept for retry) instead of being swallowed. Once the editor unmounts,
 * a late response never starts another save: unsent edits stay with the caller's local copy for recovery.
 * `onSaved` is told which snapshot the server acknowledged, so the caller can track what is still unsaved. With
 * `read`, each save takes its payload from it at send time (null: nothing left to send), so a follow-up save queued
 * during a request never resends what that request's acknowledgement already settled.
 */
export function useDraftSave<T>(url: string, value: T, enabled: boolean, dirty: boolean, initialSavedAt: string | null,
                                delay = 1500, onSaved?: (snapshot: T, savedAt: string) => void,
                                read?: () => T | null): DraftSaveState {
  const [savedAt, setSavedAt] = useState<string | null>(initialSavedAt);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const latest = useRef(value);
  const inFlight = useRef(false);
  const pending = useRef(false);
  const alive = useRef(true);
  const saved = useRef(onSaved);
  const reader = useRef(read);
  latest.current = value;
  saved.current = onSaved;
  reader.current = read;
  useEffect(() => setSavedAt(initialSavedAt), [initialSavedAt]);
  useEffect(() => {
    alive.current = true;
    return () => { alive.current = false; };
  }, [url]);

  const flush = useCallback(() => {
    if (!alive.current) return;
    if (inFlight.current) { pending.current = true; return; }
    const snapshot = reader.current ? reader.current() : latest.current;
    const sent = latest.current;  // the editor's value at send time: only a later edit triggers a follow-up save
    pending.current = false;
    if (snapshot === null) return;  // everything was acknowledged meanwhile
    inFlight.current = true;
    setSaving(true);
    put<{ draft_saved_at: string }>(url, { answers: snapshot })
      .then((r) => {
        if (!alive.current) return;
        setSavedAt(r.draft_saved_at); setError(null); saved.current?.(snapshot, r.draft_saved_at);
      })
      .catch((e) => { if (alive.current) setError(e); })
      .finally(() => {
        inFlight.current = false;
        if (!alive.current) return;  // an abandoned editor never sends again
        setSaving(false);
        if (pending.current || latest.current !== sent) flush();  // a failed save waits for an edit or retry()
      });
  }, [url]);

  useEffect(() => {
    if (!enabled || !dirty) return;
    const t = setTimeout(flush, delay);
    return () => clearTimeout(t);
  }, [value, enabled, dirty, flush, delay]);

  return { savedAt, saving, error, retry: flush };
}
