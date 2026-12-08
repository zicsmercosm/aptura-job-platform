// Microphone handling for the live interview call, kept free of React so it can be tested with a controlled transport.

export type MicInfo = { deviceId?: string; label?: string };
/** The parts of @pipecat-ai/daily-transport 1.7.4 used to switch microphones with error handling (internal fields). */
export type DailyLike = {
  _daily?: { setInputDevicesAsync?: (o: { audioDeviceId: string }) => Promise<{ mic?: MicInfo } | undefined> };
  _selectedMic?: MicInfo;
};

/**
 * Join with the chosen microphone pinned. If Daily can't join with it (unplugged, in use), join once more with the
 * default input and report it, so a missing device can't lock the candidate out of an attempt whose clock is running.
 * A failure with no chosen microphone, or of the default retry, is passed on unchanged.
 */
export async function joinWithFallback(
  chosen: string | null,
  join: (mic: string | null) => Promise<void>,
  onFallback: () => void,
  stillOwned: () => boolean = () => true,
): Promise<void> {
  try {
    await join(chosen);
  } catch (e) {
    if (e instanceof CleanupUnconfirmed) throw e; // never fall back while an earlier client may still be live
    // The retry inherits the original join's cancellation: once the page has left or ended the call, a late rejection
    // from the chosen microphone must not start a new (default-input) connection with the already-issued token.
    if (!stillOwned()) return;
    if (!chosen) throw e;
    onFallback();
    if (!stillOwned()) return;
    await join(null);
  }
}

/**
 * Which microphone the next join pins. After a fallback the default input is used on reconnects; once the candidate
 * switches back to their choice successfully, that acknowledged choice is pinned again on later reconnects.
 */
export class MicPreference {
  private useDefault = false;
  /** The device to pin for a join, or null for the default input. */
  forJoin(chosen: string | null): string | null { return this.useDefault ? null : chosen; }
  /** True when the next join uses the default input because the chosen one failed earlier. */
  get onDefault(): boolean { return this.useDefault; }
  fellBack(): void { this.useDefault = true; }
  switched(): void { this.useDefault = false; }
}

/**
 * Switch the call to the chosen microphone on the transport's Daily call object and report the outcome.
 * DailyTransport.updateMic drops this promise (a failed switch becomes an unhandled rejection that nothing reports),
 * so the promise is handled here: only this switch's own outcome is touched, and a slow switch can't fail early.
 * Resolves to "switched", "different" (Daily reports another device), "failed", or "stale" (the call was replaced).
 */
export async function switchMic(
  t: DailyLike | null,
  want: string,
  h: { isCurrent: () => boolean; onActive: (m: MicInfo) => void; onFail: () => void },
): Promise<"switched" | "different" | "failed" | "stale"> {
  const daily = t?._daily;
  if (!t || !daily?.setInputDevicesAsync) { h.onFail(); return "failed"; }
  let infos: { mic?: MicInfo } | undefined;
  try {
    infos = await daily.setInputDevicesAsync({ audioDeviceId: want });
  } catch {
    if (!h.isCurrent()) return "stale";
    h.onFail();
    return "failed";
  }
  if (!h.isCurrent()) return "stale";
  t._selectedMic = infos?.mic ?? t._selectedMic; // what the transport's own updateMic would record
  if (infos?.mic?.deviceId) h.onActive(infos.mic);
  if (infos?.mic?.deviceId !== want) { h.onFail(); return "different"; }
  return "switched";
}

/** The previous client's disconnect failed, so it may still hold the microphone: no replacement is started. */
export class CleanupUnconfirmed extends Error {
  constructor() { super("The previous connection could not be confirmed closed."); this.name = "CleanupUnconfirmed"; }
}

/**
 * Tear down the previous connection, then say whether this attempt still owns the call. Leaving during the
 * (awaited) disconnect of a failed client must stop the replacement connection from being created, and so must a
 * disconnect that fails (teardown resolves false): the old client may still be capturing audio outside the page's
 * Mute and End controls, so this throws CleanupUnconfirmed instead of starting a second client.
 */
export async function teardownStillOwned(teardown: () => Promise<boolean>, stillOwned: () => boolean): Promise<boolean> {
  if (!(await teardown())) throw new CleanupUnconfirmed();
  return stillOwned();
}
