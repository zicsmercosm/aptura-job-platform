import { expect, test } from "@playwright/test";
import { type DailyLike, joinWithFallback, switchMic } from "../lib/live-mic";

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
});
