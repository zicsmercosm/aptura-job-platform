import { expect, test } from "@playwright/test";
import { CleanupUnconfirmed, type DailyLike, MicPreference, joinWithFallback, switchMic, teardownStillOwned } from "../lib/live-mic";

// Controlled Daily transport: the fixture call has no media, so the microphone paths are checked here against a
// stand-in for the transport's Daily call object whose switch promise the test settles.
function controlled() {
  let settle!: { ok: (v: unknown) => void; fail: (e: unknown) => void };
  const calls: string[] = [];
  const t: DailyLike = {
    _selectedMic: { deviceId: "default", label: "Default" },
    _daily: {
      setInputDevicesAsync: ({ audioDeviceId }) => {
        calls.push(audioDeviceId);
        return new Promise((ok, fail) => { settle = { ok: ok as (v: unknown) => void, fail }; });
      },
    },
  };
  return { t, calls, settle: () => settle };
}
const tick = () => new Promise((r) => setTimeout(r, 0));

test.describe("live call microphone (controlled transport)", () => {
  test("a failed switch is reported once and never becomes an unhandled rejection", async () => {
    const unhandled: unknown[] = [];
    const onUnhandled = (e: unknown) => unhandled.push(e);
    process.on("unhandledRejection", onUnhandled);
    try {
      const { t, calls, settle } = controlled();
      const fails: number[] = [];
      const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: () => {}, onFail: () => fails.push(1) });
      settle().fail(new Error("NotReadableError"));
      expect(await p).toBe("failed");
      await tick();
      expect(calls).toEqual(["usb-mic"]);
      expect(fails).toHaveLength(1);
      expect(t._selectedMic?.deviceId).toBe("default");
      expect(unhandled).toEqual([]);
    } finally {
      process.off("unhandledRejection", onUnhandled);
    }
  });

  test("a slow switch that succeeds is not reported as a failure while it is pending", async () => {
    const { t, settle } = controlled();
    const fails: number[] = [], active: string[] = [];
    const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: (m) => active.push(m.deviceId!), onFail: () => fails.push(1) });
    await new Promise((r) => setTimeout(r, 2000)); // longer than the old fixed check
    expect(fails).toHaveLength(0);
    settle().ok({ mic: { deviceId: "usb-mic", label: "USB mic" } });
    expect(await p).toBe("switched");
    expect(fails).toHaveLength(0);
    expect(active).toEqual(["usb-mic"]);
    expect(t._selectedMic?.deviceId).toBe("usb-mic");
  });

  test("Daily reporting another device is shown and reported", async () => {
    const { t, settle } = controlled();
    const fails: number[] = [], active: string[] = [];
    const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: (m) => active.push(m.deviceId!), onFail: () => fails.push(1) });
    settle().ok({ mic: { deviceId: "laptop-mic", label: "Laptop" } });
    expect(await p).toBe("different");
    expect(active).toEqual(["laptop-mic"]);
    expect(fails).toHaveLength(1);
  });

  test("an outcome after the call was replaced is ignored", async () => {
    const { t, settle } = controlled();
    let current = true;
    const fails: number[] = [];
    const p = switchMic(t, "usb-mic", { isCurrent: () => current, onActive: () => fails.push(2), onFail: () => fails.push(1) });
    current = false;
    settle().fail(new Error("call left"));
    expect(await p).toBe("stale");
    expect(fails).toEqual([]);
  });

  test("an unrelated rejection is left alone: no global rejection handler is installed", async () => {
    const g = globalThis as unknown as { addEventListener?: (type: string, fn: unknown) => void };
    const original = g.addEventListener;
    const registered: string[] = [];
    g.addEventListener = (type: string) => { registered.push(type); };
    const before = process.listenerCount("unhandledRejection");
    try {
      const { t, settle } = controlled();
      const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: () => {}, onFail: () => {} });
      expect(process.listenerCount("unhandledRejection")).toBe(before); // nothing listens globally while it is pending
      settle().fail(new Error("NotReadableError"));
      expect(await p).toBe("failed");
      expect(registered).toEqual([]);
      expect(process.listenerCount("unhandledRejection")).toBe(before);
    } finally {
      g.addEventListener = original;
    }
  });

  test("an unrelated rejection during a switch still reaches the global handler (nothing suppresses it)", async () => {
    // Swap out the runner's own handler for this test so the unrelated rejection can be observed, then restore it.
    const runner = process.listeners("unhandledRejection");
    process.removeAllListeners("unhandledRejection");
    const seen: unknown[] = [];
    process.on("unhandledRejection", (e) => { seen.push(e); });
    try {
      for (const outcome of ["fail", "ok"] as const) {
        const { t, settle } = controlled();
        const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: () => {}, onFail: () => {} });
        const unrelated = new Error(`unrelated-${outcome}`);
        void Promise.reject(unrelated); // someone else's rejection while the switch is pending
        if (outcome === "fail") settle().fail(new Error("NotReadableError")); else settle().ok({ mic: { deviceId: "usb-mic" } });
        await p;
        await new Promise((r) => setTimeout(r, 50));
        expect(seen).toContain(unrelated);
      }
      expect(seen.map((e) => (e as Error).message)).not.toContain("NotReadableError"); // the switch's own failure is handled
    } finally {
      process.removeAllListeners("unhandledRejection");
      for (const l of runner) process.on("unhandledRejection", l as (...a: unknown[]) => void);
    }
  });

  test("a chosen microphone that can't join falls back to the default once", async () => {
    const joins: (string | null)[] = [];
    let fallbacks = 0;
    await joinWithFallback("usb-mic", async (mic) => { joins.push(mic); if (mic) throw new Error("NotFoundError"); }, () => fallbacks++);
    expect(joins).toEqual(["usb-mic", null]);
    expect(fallbacks).toBe(1);
  });

  test("a join failure without a chosen microphone, or of the default retry, is passed on", async () => {
    await expect(joinWithFallback(null, async () => { throw new Error("room full"); }, () => {})).rejects.toThrow("room full");
    let fallbacks = 0;
    await expect(joinWithFallback("usb-mic", async () => { throw new Error("network"); }, () => fallbacks++)).rejects.toThrow("network");
    expect(fallbacks).toBe(1);
  });

  test("a join that fails after the page left the call doesn't start a default-input connection", async () => {
    const joins: (string | null)[] = [];
    let owned = true, fallbacks = 0;
    await joinWithFallback("usb-mic", async (mic) => {
      joins.push(mic);
      owned = false; // the page tears the call down while the chosen-mic join is still pending
      throw new Error("left");
    }, () => fallbacks++, () => owned);
    expect(joins).toEqual(["usb-mic"]);
    expect(fallbacks).toBe(0);
  });

  test("after a fallback, a successful switch back pins the chosen microphone on later reconnects", async () => {
    const pref = new MicPreference();
    expect(pref.forJoin("usb-mic")).toBe("usb-mic");
    await joinWithFallback(pref.forJoin("usb-mic"), async (mic) => { if (mic) throw new Error("NotFoundError"); }, () => pref.fellBack());
    expect(pref.onDefault).toBe(true);
    expect(pref.forJoin("usb-mic")).toBeNull(); // reconnects keep the default while the choice is unavailable
    const { t, settle } = controlled();
    const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: () => {}, onFail: () => {} });
    settle().ok({ mic: { deviceId: "usb-mic" } });
    if ((await p) === "switched") pref.switched();
    expect(pref.forJoin("usb-mic")).toBe("usb-mic"); // the acknowledged choice holds on the next reconnect
  });

  test("a switch that fails or lands elsewhere keeps the default for reconnects", async () => {
    for (const outcome of ["fail", "different"] as const) {
      const pref = new MicPreference();
      pref.fellBack();
      const { t, settle } = controlled();
      const p = switchMic(t, "usb-mic", { isCurrent: () => true, onActive: () => {}, onFail: () => {} });
      if (outcome === "fail") settle().fail(new Error("NotReadableError")); else settle().ok({ mic: { deviceId: "laptop-mic" } });
      if ((await p) === "switched") pref.switched();
      expect(pref.forJoin("usb-mic")).toBeNull();
    }
  });

  test("leaving while the failed client disconnects stops the default-input retry before a client is created", async () => {
    let session = 1;
    const mine = session, owned = () => session === mine;
    const created: (string | null)[] = [];
    // The page's join: tear down the previous client (awaited), then create and connect a new one.
    const join = async (mic: string | null) => {
      const teardown = async () => {
        if (mic === null) session += 1; // the candidate leaves while the failed chosen-mic client is disconnecting
        await new Promise((r) => setTimeout(r, 10));
        return true;
      };
      if (!(await teardownStillOwned(teardown, owned))) return;
      created.push(mic);
      if (mic) throw new Error("NotFoundError");
    };
    await joinWithFallback("usb-mic", join, () => {}, owned);
    expect(created).toEqual(["usb-mic"]); // no default-input client after leaving
  });

  test("a failed disconnect of the earlier client blocks the default-input retry and is reported", async () => {
    const created: (string | null)[] = [];
    let fallbacks = 0, live = 0;
    const join = async (mic: string | null) => {
      const teardown = async () => live === 0; // the chosen-mic client's disconnect rejected: it may still be live
      if (!(await teardownStillOwned(teardown, () => true))) return;
      created.push(mic);
      live += 1;
      if (mic) throw new Error("NotFoundError"); // the join failed after the client was created
    };
    await expect(joinWithFallback("usb-mic", join, () => fallbacks++)).rejects.toBeInstanceOf(CleanupUnconfirmed);
    expect(created).toEqual(["usb-mic"]); // no second client while the first may still hold the microphone
    expect(fallbacks).toBe(1);
  });

  test("a failed disconnect before the first join is never answered with a fallback", async () => {
    let fallbacks = 0;
    const join = async () => { if (!(await teardownStillOwned(async () => false, () => true))) return; };
    await expect(joinWithFallback("usb-mic", join, () => fallbacks++)).rejects.toBeInstanceOf(CleanupUnconfirmed);
    expect(fallbacks).toBe(0);
  });
});
