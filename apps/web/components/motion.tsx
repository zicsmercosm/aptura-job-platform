"use client";
/**
 * Motion presets for the whole app (Motion for React, `motion/react`).
 *
 * Rules: short (150–300 ms), opacity and transform only, and everything runs under <MotionConfig reducedMotion="user">
 * so people who ask for reduced motion get instant transform changes. Entrance animations run once on mount: they are
 * keyed by stable ids, never by query data, so background refetches (the ops dashboard polls) don't replay them.
 * Never wrap an editor or an attempt in a keyed transition: remounting would drop local state and interrupt draft saves.
 */
import { AnimatePresence, MotionConfig, motion, useReducedMotion, type HTMLMotionProps, type Transition } from "motion/react";
import * as React from "react";
import { cn } from "@/lib/cn";

export const ease = { out: [0.22, 1, 0.36, 1] as const, inOut: [0.65, 0, 0.35, 1] as const };
export const dur = { fast: 0.15, base: 0.2, slow: 0.28 };
export const transitions = {
  fast: { duration: dur.fast, ease: ease.out } satisfies Transition,
  base: { duration: dur.base, ease: ease.out } satisfies Transition,
  slow: { duration: dur.slow, ease: ease.out } satisfies Transition,
  // snappy spring for layout moves (active navigation pill, sidebar width)
  layout: { type: "spring", stiffness: 520, damping: 42, mass: 0.9 } satisfies Transition,
};

// Account preference (Settings → Appearance), kept in localStorage so it applies before the account loads:
// "system" follows the OS setting, "reduce" always reduces motion, "full" never does.
export const MOTION_PREF_KEY = "aptura-motion";
const MOTION_EVENT = "aptura-motion-change";
export function setMotionPreference(pref: "system" | "reduce" | "full") {
  localStorage.setItem(MOTION_PREF_KEY, pref);
  window.dispatchEvent(new Event(MOTION_EVENT));
}

export function MotionProvider({ children }: { children: React.ReactNode }) {
  const [pref, setPref] = React.useState<"user" | "always" | "never">("user");
  React.useEffect(() => {
    const read = () => { const v = localStorage.getItem(MOTION_PREF_KEY); setPref(v === "reduce" ? "always" : v === "full" ? "never" : "user"); };
    read();
    window.addEventListener(MOTION_EVENT, read);
    window.addEventListener("storage", read);
    return () => { window.removeEventListener(MOTION_EVENT, read); window.removeEventListener("storage", read); };
  }, []);
  return <MotionConfig reducedMotion={pref} transition={transitions.base}>{children}</MotionConfig>;
}

/** Fades content in once with a small upward offset. */
export function FadeIn({ delay = 0, y = 6, className, children, ...rest }: HTMLMotionProps<"div"> & { delay?: number; y?: number }) {
  return (
    <motion.div initial={{ opacity: 0, y }} animate={{ opacity: 1, y: 0 }} transition={{ ...transitions.base, delay }} className={className} {...rest}>
      {children}
    </motion.div>
  );
}

const staggerParent = { hidden: {}, show: { transition: { staggerChildren: 0.04, delayChildren: 0.02 } } };
const staggerChild = { hidden: { opacity: 0, y: 6 }, show: { opacity: 1, y: 0, transition: transitions.base } };

/** Children marked <StaggerItem> enter one after another, once. */
export function StaggerGroup({ className, children, as = "div", ...rest }: HTMLMotionProps<"div"> & { as?: "div" | "ul" | "section" }) {
  const Comp = as === "ul" ? motion.ul : as === "section" ? motion.section : motion.div;
  return <Comp variants={staggerParent} initial="hidden" animate="show" className={className} {...(rest as object)}>{children}</Comp>;
}

export function StaggerItem({ className, children, as = "div", ...rest }: HTMLMotionProps<"div"> & { as?: "div" | "li" }) {
  const Comp = as === "li" ? motion.li : motion.div;
  return <Comp variants={staggerChild} className={className} {...(rest as object)}>{children}</Comp>;
}

/** Height + opacity reveal for dynamic form fields and expandable sections. */
export function Reveal({ show, children, className }: { show: boolean; children: React.ReactNode; className?: string }) {
  return (
    <AnimatePresence initial={false}>
      {show && (
        <motion.div key="reveal" initial={{ opacity: 0, height: 0 }} animate={{ opacity: 1, height: "auto" }} exit={{ opacity: 0, height: 0 }}
          transition={transitions.base} className={cn("overflow-hidden", className)}>
          {children}
        </motion.div>
      )}
    </AnimatePresence>
  );
}

/** Crossfade between steps or tabs. Keyed by the step id so only the panel content swaps; parent state is untouched. */
export function SwapPanel({ id, children, className, direction = 0 }: { id: string; children: React.ReactNode; className?: string; direction?: number }) {
  return (
    <AnimatePresence mode="wait" initial={false}>
      <motion.div key={id} initial={{ opacity: 0, x: direction * 12 }} animate={{ opacity: 1, x: 0 }} exit={{ opacity: 0, x: direction * -12 }}
        transition={transitions.fast} className={className}>
        {children}
      </motion.div>
    </AnimatePresence>
  );
}

type ProgressTone = "primary" | "success" | "warning" | "danger" | "muted";
const BAR: Record<ProgressTone, string> = { primary: "bg-primary", success: "bg-success", warning: "bg-warning", danger: "bg-danger", muted: "bg-subtle" };

/**
 * Determinate progress bar (value of max). Animates from 0 on mount, then to new values; it never invents progress.
 * Pass a label so the bar has an accessible name.
 */
export function AnimatedProgress({ value, max = 100, tone = "primary", label, className, size = "md" }: { value: number; max?: number; tone?: ProgressTone; label: string; className?: string; size?: "sm" | "md" }) {
  const pct = max > 0 ? Math.max(0, Math.min(100, (100 * value) / max)) : 0;
  return (
    <div role="progressbar" aria-label={label} aria-valuemin={0} aria-valuemax={max} aria-valuenow={value}
      className={cn("w-full overflow-hidden rounded-full bg-surface-3", size === "sm" ? "h-1.5" : "h-2", className)}>
      <motion.div className={cn("h-full origin-left rounded-full", BAR[tone])} initial={{ scaleX: 0 }} animate={{ scaleX: pct / 100 }} transition={transitions.slow} />
    </div>
  );
}

/** Indeterminate "working" indicator for AI processing: three pulsing dots, no fake percentage. */
export function ProcessingDots({ className }: { className?: string }) {
  const reduce = useReducedMotion();
  return (
    <span className={cn("inline-flex items-center gap-1", className)} aria-hidden>
      {[0, 1, 2].map((i) => (
        <motion.span key={i} className="size-1.5 rounded-full bg-current"
          animate={reduce ? { opacity: 0.6 } : { opacity: [0.25, 1, 0.25] }}
          transition={reduce ? { duration: 0 } : { duration: 1.1, repeat: Infinity, delay: i * 0.18, ease: "easeInOut" }} />
      ))}
    </span>
  );
}

export { AnimatePresence, motion, useReducedMotion };
