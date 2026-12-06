"use client";
import { useCallback, useEffect, useRef, useState } from "react";
import { put } from "@/lib/api";

export type DraftSaveState = { savedAt: string | null; saving: boolean; error: unknown; retry: () => void };

/**
 * Server-side draft autosave. Saves `value` a moment after it changes, but only once `dirty` is true (a user edit, or a
 * local copy known to be newer than the server's), so restoring a draft never writes it back over a newer one.
 * At most one save is in flight; edits made meanwhile are sent after it finishes, so an older snapshot can never
 * arrive last. A failed save is reported (and kept for retry) instead of being swallowed.
 */
export function useDraftSave<T>(url: string, value: T, enabled: boolean, dirty: boolean, initialSavedAt: string | null,
                                delay = 1500): DraftSaveState {
  const [savedAt, setSavedAt] = useState<string | null>(initialSavedAt);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<unknown>(null);
  const latest = useRef(value);
  const inFlight = useRef(false);
  const pending = useRef(false);
  latest.current = value;
  useEffect(() => setSavedAt(initialSavedAt), [initialSavedAt]);

  const flush = useCallback(() => {
    if (inFlight.current) { pending.current = true; return; }
    inFlight.current = true;
    pending.current = false;
    setSaving(true);
    const snapshot = latest.current;
    put<{ draft_saved_at: string }>(url, { answers: snapshot })
      .then((r) => { setSavedAt(r.draft_saved_at); setError(null); })
      .catch((e) => setError(e))
      .finally(() => {
        inFlight.current = false;
        setSaving(false);
        if (pending.current || latest.current !== snapshot) flush();
      });
  }, [url]);

  useEffect(() => {
    if (!enabled || !dirty) return;
    const t = setTimeout(flush, delay);
    return () => clearTimeout(t);
  }, [value, enabled, dirty, flush, delay]);

  return { savedAt, saving, error, retry: flush };
}
