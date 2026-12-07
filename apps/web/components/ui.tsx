"use client";
import { AlertTriangle, CheckCircle2, CircleAlert, Info, Inbox, Loader2, OctagonX, ShieldAlert, X, type LucideIcon } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { createPortal } from "react-dom";
import { AnimatePresence, motion, transitions } from "@/components/motion";
import { cn } from "@/lib/cn";

/* ───────────────────────────── Actions ───────────────────────────── */

type Variant = "primary" | "secondary" | "ghost" | "danger" | "success";
type Size = "sm" | "md" | "lg";

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: Variant;
  size?: Size;
  loading?: boolean;
};

const variants: Record<Variant, string> = {
  primary: "bg-primary text-primary-foreground shadow-xs hover:bg-primary-hover",
  secondary: "border border-border bg-surface text-foreground shadow-xs hover:border-border-strong hover:bg-surface-2",
  ghost: "text-foreground hover:bg-surface-3",
  danger: "bg-danger text-white shadow-xs hover:brightness-95 dark:text-background",
  success: "bg-success text-white shadow-xs hover:brightness-95 dark:text-background",
};
const sizes: Record<Size, string> = { sm: "h-8 gap-1.5 px-3 text-[13px]", md: "h-9 gap-2 px-3.5 text-sm", lg: "h-11 gap-2 px-5 text-[15px]" };
const base =
  "inline-flex shrink-0 select-none items-center justify-center whitespace-nowrap rounded-lg font-medium transition-[background-color,border-color,color,box-shadow,filter,transform] duration-150 active:translate-y-px disabled:pointer-events-none disabled:opacity-50 [&_svg]:size-4 [&_svg]:shrink-0";

export const buttonClass = (variant: Variant = "primary", size: Size = "md", className?: string) => cn(base, sizes[size], variants[variant], className);

export function Button({ variant = "primary", size = "md", loading, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button className={buttonClass(variant, size, className)} disabled={disabled || loading} aria-busy={loading || undefined} {...rest}>
      {loading && <Loader2 className="animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function LinkButton({ href, variant = "primary", size = "md", className, children, ...rest }: { href: string; variant?: Variant; size?: Size; className?: string; children: React.ReactNode } & Omit<React.AnchorHTMLAttributes<HTMLAnchorElement>, "href">) {
  return <Link href={href} className={buttonClass(variant, size, className)} {...rest}>{children}</Link>;
}

/* ───────────────────────────── Form controls ───────────────────────────── */

const control =
  "w-full rounded-lg border border-border bg-surface text-sm text-foreground shadow-xs transition-[border-color,box-shadow] placeholder:text-subtle hover:border-border-strong focus-visible:border-primary focus-visible:outline-none focus-visible:ring-3 focus-visible:ring-primary/20 disabled:cursor-not-allowed disabled:bg-surface-2 disabled:opacity-70 aria-invalid:border-danger aria-invalid:focus-visible:ring-danger/20";

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(function Input({ className, type, ...rest }, ref) {
  const plain = type === "checkbox" || type === "radio" || type === "file";
  return <input ref={ref} type={type} className={plain ? className : cn(control, "h-9 px-3", className)} {...rest} />;
});

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea({ className, ...rest }, ref) {
  return <textarea ref={ref} className={cn(control, "px-3 py-2 leading-relaxed", className)} {...rest} />;
});

export function Select({ className, ...rest }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn(control, "h-9 cursor-pointer px-2.5 pr-8", className)} {...rest} />;
}

/**
 * Label + control + description + error. When `htmlFor` names the child control, the description and error are wired
 * to it with aria-describedby and the control gets aria-invalid, so screen readers announce them.
 */
export function Field({ label, hint, error, required, children, htmlFor, className }: { label: React.ReactNode; hint?: React.ReactNode; error?: React.ReactNode; required?: boolean; children: React.ReactNode; htmlFor?: string; className?: string }) {
  const hintId = htmlFor && hint ? `${htmlFor}-hint` : undefined;
  const errorId = htmlFor && error ? `${htmlFor}-error` : undefined;
  const describedBy = [hintId, errorId].filter(Boolean).join(" ") || undefined;
  let control = children;
  if (htmlFor && describedBy && React.isValidElement<Record<string, unknown>>(children) && children.props.id === htmlFor) {
    control = React.cloneElement(children, {
      "aria-describedby": [children.props["aria-describedby"], describedBy].filter(Boolean).join(" "),
      ...(error ? { "aria-invalid": true } : {}),
    });
  }
  return (
    <div className={cn("space-y-1.5", className)}>
      <label htmlFor={htmlFor} className="block text-[13px] font-medium text-foreground">
        {label}{required && <span className="ml-0.5 text-danger" aria-hidden>*</span>}
      </label>
      {control}
      {hint && <p id={hintId} className="text-xs leading-relaxed text-muted">{hint}</p>}
      {error && <p id={errorId} className="flex items-center gap-1 text-xs font-medium text-danger"><CircleAlert className="size-3.5" aria-hidden />{error}</p>}
    </div>
  );
}

/* ───────────────────────────── Layout ───────────────────────────── */

export function Card({ className, children, ...rest }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border border-border bg-surface p-5 shadow-xs", className)} {...rest}>{children}</div>;
}

/** Title row for a card or page section: optional icon, short description, and actions on the right. */
export function SectionHeader({ title, description, icon: Icon, action, as: H = "h2", className, id }: { title: React.ReactNode; description?: React.ReactNode; icon?: LucideIcon; action?: React.ReactNode; as?: "h2" | "h3"; className?: string; id?: string }) {
  return (
    <div className={cn("flex flex-wrap items-start justify-between gap-x-4 gap-y-2", className)}>
      <div className="min-w-0">
        <H id={id} className="flex items-center gap-2 text-[15px] font-semibold text-foreground">
          {Icon && <Icon className="size-4 shrink-0 text-muted" aria-hidden />}{title}
        </H>
        {description && <p className="mt-0.5 text-[13px] leading-relaxed text-muted">{description}</p>}
      </div>
      {action && <div className="flex shrink-0 flex-wrap items-center gap-2">{action}</div>}
    </div>
  );
}

export function PageHeader({ title, subtitle, actions, eyebrow }: { title: React.ReactNode; subtitle?: React.ReactNode; actions?: React.ReactNode; eyebrow?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-x-6 gap-y-4 sm:mb-8">
      <div className="min-w-0 max-w-3xl">
        {eyebrow && <p className="mb-1 text-xs font-medium uppercase tracking-wider text-muted">{eyebrow}</p>}
        <h1 className="text-[22px] font-semibold leading-tight tracking-tight text-foreground sm:text-2xl">{title}</h1>
        {subtitle && <div className="mt-1.5 text-sm leading-relaxed text-muted">{subtitle}</div>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

/** Label/value pair for metrics. `value === null` means the data is unavailable, which is shown differently from 0. */
export function Stat({ label, value, hint, icon: Icon, tone, className, href }: { label: string; value: React.ReactNode | null; hint?: React.ReactNode; icon?: LucideIcon; tone?: "danger" | "warning" | "success"; className?: string; href?: string }) {
  const body = (
    <>
      <p className="flex items-center gap-1.5 text-[13px] font-medium text-muted">{Icon && <Icon className="size-4" aria-hidden />}{label}</p>
      <p className={cn("tnum mt-2 text-[26px] font-semibold leading-none tracking-tight", value === null && "text-base font-medium text-subtle", tone === "danger" && "text-danger", tone === "warning" && "text-warning", tone === "success" && "text-success")}>
        {value === null ? "Unavailable" : value}
      </p>
      {hint && <p className="mt-2 text-xs text-muted">{hint}</p>}
    </>
  );
  const cls = cn("rounded-xl border border-border bg-surface p-4 shadow-xs", href && "block transition-colors hover:border-border-strong hover:bg-surface-2", className);
  return href ? <Link href={href} className={cls}>{body}</Link> : <div className={cls}>{body}</div>;
}

/* ───────────────────────────── Status ───────────────────────────── */

const tones = {
  neutral: "bg-surface-2 text-muted ring-border",
  info: "bg-info-soft text-info ring-info-border",
  success: "bg-success-soft text-success ring-success-border",
  warning: "bg-warning-soft text-warning ring-warning-border",
  danger: "bg-danger-soft text-danger ring-danger-border",
};
export type Tone = keyof typeof tones;
const DOT: Record<Tone, string> = { neutral: "bg-subtle", info: "bg-info", success: "bg-success", warning: "bg-warning", danger: "bg-danger" };

export function Badge({ tone = "neutral", children, className, dot }: { tone?: Tone; children: React.ReactNode; className?: string; dot?: boolean }) {
  return (
    <span className={cn("inline-flex items-center gap-1.5 whitespace-nowrap rounded-md px-1.5 py-0.5 text-xs font-medium ring-1 ring-inset", tones[tone], className)}>
      {dot && <span className={cn("size-1.5 rounded-full", DOT[tone])} aria-hidden />}
      {children}
    </span>
  );
}

const STATUS_TONES: Record<string, Tone> = {
  published: "success", open: "success", passed: "success", accepted: "success", verified: "success", signed: "success",
  assigned: "success", ready: "success", satisfied: "success", ready_to_staff: "success", succeeded: "success", completed: "info",
  draft: "neutral", closed: "neutral", withdrawn: "neutral", declined: "neutral", expired: "neutral", none: "neutral",
  submitted: "info", assessing: "info", under_review: "warning", in_progress: "info", grading: "info", auto_graded: "warning",
  awaiting_review: "warning", pending: "warning", sent: "warning", invited: "warning", requirements_pending: "warning",
  queued: "info", processing: "info", manual_required: "warning", qualified_not_ready: "warning", outdated: "warning",
  rejected: "danger", failed: "danger", removed: "danger", grading_failed: "danger",
  paid: "success", approved: "success", filled: "success", awaiting_approval: "warning", offered: "warning",
  partially_filled: "info", viewed: "info", applied: "success", revoked: "neutral", released: "neutral", resolved: "success",
  cancelled: "neutral", shared: "warning", responded: "info", dismissed: "neutral", confirmed_violation: "danger",
};

const STATUS_TEXT: Record<string, string> = {
  under_review: "Under review", auto_graded: "Graded – needs decision", awaiting_review: "Needs manual grading",
  requirements_pending: "Project test pending", ready_to_staff: "Ready to staff", qualified_not_ready: "Onboarding incomplete",
  manual_required: "Needs your input", in_progress: "In progress", satisfied: "Passed",
  awaiting_approval: "Awaiting approval", pending: "Pending", partially_filled: "Partially filled",
  shared: "Shared with expert", responded: "Expert responded", confirmed_violation: "Confirmed violation",
};

export const statusTone = (status: string): Tone => STATUS_TONES[status] ?? "neutral";

export function StatusBadge({ status }: { status: string }) {
  return <Badge dot tone={statusTone(status)}>{STATUS_TEXT[status] ?? status.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase())}</Badge>;
}

/* ───────────────────────────── Feedback ───────────────────────────── */

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted" role="status" aria-live="polite">
      <Loader2 className="size-4 animate-spin" aria-hidden /> {label}…
    </div>
  );
}

/** Placeholder block while content loads; keeps the layout from jumping. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden className={cn("animate-pulse rounded-md bg-surface-3", className)} />;
}

/** Page-level loading: a few skeleton rows instead of a bare spinner, with a polite status for screen readers. */
export function PageSkeleton({ label = "Loading", rows = 3 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="space-y-6">
      <span className="sr-only">{label}…</span>
      <div className="space-y-2"><Skeleton className="h-7 w-56" /><Skeleton className="h-4 w-80 max-w-full" /></div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">{Array.from({ length: 4 }, (_, i) => <Skeleton key={i} className="h-24 rounded-xl" />)}</div>
      {Array.from({ length: rows }, (_, i) => <Skeleton key={i} className="h-28 rounded-xl" />)}
    </div>
  );
}

export function Empty({ title, children, action, icon: Icon = Inbox, className }: { title: string; children?: React.ReactNode; action?: React.ReactNode; icon?: LucideIcon; className?: string }) {
  return (
    <div className={cn("flex flex-col items-center rounded-xl border border-dashed border-border-strong bg-surface/50 px-6 py-10 text-center", className)}>
      <span className="grid size-10 place-items-center rounded-full bg-surface-3 text-muted"><Icon className="size-5" aria-hidden /></span>
      <p className="mt-3 text-sm font-medium text-foreground">{title}</p>
      {children && <div className="mt-1 max-w-md text-sm text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

const CALLOUT: Record<Exclude<Tone, "neutral"> | "neutral", { cls: string; icon: LucideIcon }> = {
  neutral: { cls: "border-border bg-surface-2 text-foreground", icon: Info },
  info: { cls: "border-info-border bg-info-soft text-foreground [&_[data-icon]]:text-info", icon: Info },
  success: { cls: "border-success-border bg-success-soft text-foreground [&_[data-icon]]:text-success", icon: CheckCircle2 },
  warning: { cls: "border-warning-border bg-warning-soft text-foreground [&_[data-icon]]:text-warning", icon: AlertTriangle },
  danger: { cls: "border-danger-border bg-danger-soft text-foreground [&_[data-icon]]:text-danger", icon: OctagonX },
};

/** Inline message box: simulated-data labels, success confirmations, warnings. Use ErrorBox for API errors. */
export function Callout({ tone = "info", title, children, action, className, icon, role }: { tone?: Tone; title?: React.ReactNode; children?: React.ReactNode; action?: React.ReactNode; className?: string; icon?: LucideIcon; role?: "status" | "alert" | "note" }) {
  const c = CALLOUT[tone];
  const Icon = icon ?? c.icon;
  return (
    <div role={role} className={cn("flex gap-3 rounded-lg border p-3 text-sm", c.cls, className)}>
      <Icon data-icon className="mt-0.5 size-4 shrink-0 text-muted" aria-hidden />
      <div className="min-w-0 flex-1">
        {title && <p className="font-medium">{title}</p>}
        {children && <div className={cn("leading-relaxed", title ? "mt-0.5 text-muted" : "")}>{children}</div>}
      </div>
      {action && <div className="shrink-0 self-center">{action}</div>}
    </div>
  );
}

/** Retryable inline load error, for a section whose query failed. */
export function LoadError({ what, onRetry }: { what: string; onRetry?: () => void }) {
  return (
    <Callout tone="danger" role="alert" title={`Couldn't load ${what}`} action={onRetry && <Button size="sm" variant="secondary" onClick={onRetry}>Try again</Button>}>
      Check your connection; nothing was changed.
    </Callout>
  );
}

type FindingLike = { code: string; policy_id: string; policy_version: string; severity: string; field: string | null; explanation: string; resolution: string };
const SEVERITY: Record<string, { label: string; tone: Tone; icon: LucideIcon }> = {
  blocked: { label: "Blocked", tone: "danger", icon: OctagonX },
  human_review: { label: "Needs human review", tone: "warning", icon: ShieldAlert },
  warning: { label: "Warning", tone: "warning", icon: AlertTriangle },
};

/** Structured compliance findings: what is blocked, why, which policy (and version) says so, and what to do next. */
export function FindingList({ findings }: { findings: FindingLike[] }) {
  if (!findings.length) return null;
  return (
    <ul className="mt-2 space-y-2">
      {findings.map((f, i) => {
        const s = SEVERITY[f.severity] ?? { label: f.severity, tone: "neutral" as Tone, icon: Info };
        return (
          <li key={f.code + (f.field ?? "") + i} className="rounded-lg border border-border bg-surface p-3 text-foreground shadow-xs">
            <div className="flex flex-wrap items-start gap-2">
              <Badge tone={s.tone}><s.icon className="size-3" aria-hidden />{s.label}</Badge>
              <span className="min-w-0 flex-1 font-medium">{f.explanation}</span>
            </div>
            <p className="mt-1.5 text-[13px] text-foreground"><span className="font-medium text-muted">Next step: </span>{f.resolution}</p>
            <p className="mt-1 text-xs text-muted">
              {f.field && <>Field <code className="font-mono">{f.field}</code> · </>}Policy {f.policy_id} v{f.policy_version} · <code className="font-mono">{f.code}</code>
            </p>
          </li>
        );
      })}
    </ul>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as { message?: string; blockedBy?: { code: string; message: string }[]; findings?: FindingLike[] };
  return (
    <div role="alert" className="rounded-lg border border-danger-border bg-danger-soft p-3 text-sm">
      <p className="flex items-start gap-2 font-medium text-danger"><CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />{e.message ?? "Something went wrong"}</p>
      {e.blockedBy && e.blockedBy.length > 0 && (
        <ul className="mt-1.5 list-disc space-y-0.5 pl-11 text-foreground">{e.blockedBy.map((b) => <li key={b.code + b.message}>{b.message}</li>)}</ul>
      )}
      {e.findings && <FindingList findings={e.findings} />}
    </div>
  );
}

export type Declaration = { key: string; id: string; policy_id: string; policy_version: string; text: string };

/** Required declarations as checkboxes. Each names the policy and version it belongs to. */
export function DeclarationChecklist({ items, checked, onChange }: { items: Declaration[]; checked: string[]; onChange: (keys: string[]) => void }) {
  if (!items.length) return null;
  const done = items.filter((d) => checked.includes(d.key)).length;
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 flex w-full items-center justify-between text-sm font-medium">
        <span>Declarations <span className="text-danger" aria-hidden>*</span></span>
        <span className="tnum text-xs font-normal text-muted">{done} of {items.length} confirmed</span>
      </legend>
      {items.map((d) => {
        const on = checked.includes(d.key);
        return (
          <label key={d.key} className={cn("flex cursor-pointer items-start gap-3 rounded-lg border p-3 text-sm transition-colors", on ? "border-primary/40 bg-primary-soft" : "border-border bg-surface hover:border-border-strong")}>
            <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={on} aria-label={d.text}
              onChange={(e) => onChange(e.target.checked ? [...checked, d.key] : checked.filter((k) => k !== d.key))} />
            <span>{d.text}<span className="mt-0.5 block text-xs text-muted">{d.policy_id} · version {d.policy_version}</span></span>
          </label>
        );
      })}
    </fieldset>
  );
}

/* ───────────────────────────── Overlays ───────────────────────────── */

const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Focus management shared by Modal and Drawer: moves focus inside on open, keeps Tab inside, closes on Escape,
 * locks page scroll and returns focus to the trigger on close.
 */
function useDialogFocus(open: boolean, ref: React.RefObject<HTMLElement | null>, onClose: () => void) {
  const closeRef = React.useRef(onClose);
  React.useEffect(() => { closeRef.current = onClose; });
  React.useEffect(() => {
    if (!open) return;
    const trigger = document.activeElement as HTMLElement | null;
    const overflow = document.body.style.overflow;
    document.body.style.overflow = "hidden";
    const t = window.setTimeout(() => {
      const el = ref.current;
      if (!el || el.contains(document.activeElement)) return;
      const auto = el.querySelector<HTMLElement>("[data-autofocus]") ?? el.querySelector<HTMLElement>("input:not([type=hidden]):not([disabled]), textarea, select") ?? el;
      auto.focus();
    }, 0);
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") { e.stopPropagation(); closeRef.current(); return; }
      if (e.key !== "Tab" || !ref.current) return;
      const items = Array.from(ref.current.querySelectorAll<HTMLElement>(FOCUSABLE)).filter((x) => x.offsetParent !== null);
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.clearTimeout(t);
      window.removeEventListener("keydown", onKey);
      document.body.style.overflow = overflow;
      if (trigger && document.contains(trigger)) trigger.focus();
    };
  }, [open, ref]);
}

function Portal({ children }: { children: React.ReactNode }) {
  const [mounted, setMounted] = React.useState(false);
  React.useEffect(() => setMounted(true), []);
  return mounted ? createPortal(children, document.body) : null;
}

export function Modal({ open, onClose, title, children, description, size = "md" }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode; description?: React.ReactNode; size?: "md" | "lg" }) {
  const ref = React.useRef<HTMLDivElement>(null);
  const id = React.useId();
  useDialogFocus(open, ref, onClose);
  return (
    <Portal>
      <AnimatePresence>
        {open && (
          <motion.div key="modal" className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-overlay p-4 pt-[8vh] sm:pt-[10vh]"
            initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={transitions.fast} onMouseDown={onClose}>
            <motion.div ref={ref} role="dialog" aria-modal="true" aria-labelledby={`${id}-t`} tabIndex={-1}
              className={cn("relative w-full rounded-xl border border-border bg-surface p-5 shadow-pop outline-none sm:p-6", size === "lg" ? "max-w-2xl" : "max-w-lg")}
              initial={{ opacity: 0, y: 8, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 4, scale: 0.98 }} transition={transitions.base}
              onMouseDown={(e) => e.stopPropagation()}>
              <div className="mb-4 pr-8">
                <h2 id={`${id}-t`} className="text-base font-semibold">{title}</h2>
                {description && <p className="mt-1 text-sm text-muted">{description}</p>}
              </div>
              <button type="button" onClick={onClose} aria-label="Close dialog" className="absolute right-3 top-3 rounded-md p-1.5 text-muted transition-colors hover:bg-surface-3 hover:text-foreground"><X className="size-4" /></button>
              {children}
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </Portal>
  );
}

/** Side sheet: mobile navigation and secondary panels. Same focus rules as Modal. */
export function Drawer({ open, onClose, title, children, side = "left", className, hideTitle }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode; side?: "left" | "right"; className?: string; hideTitle?: boolean }) {
  const ref = React.useRef<HTMLDivElement>(null);
  const id = React.useId();
  useDialogFocus(open, ref, onClose);
  const x = side === "left" ? "-100%" : "100%";
  return (
    <Portal>
      <AnimatePresence>
        {open && (
          <motion.div key="drawer" className="fixed inset-0 z-50" initial={{ opacity: 1 }} exit={{ opacity: 1 }}>
            <motion.div className="absolute inset-0 bg-overlay" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} transition={transitions.fast} onClick={onClose} />
            <motion.div ref={ref} role="dialog" aria-modal="true" aria-labelledby={`${id}-t`} tabIndex={-1}
              className={cn("absolute inset-y-0 flex w-[min(20rem,88vw)] flex-col border-border bg-surface shadow-pop outline-none", side === "left" ? "left-0 border-r" : "right-0 border-l", className)}
              initial={{ x }} animate={{ x: 0 }} exit={{ x }} transition={transitions.slow}>
              <div className={cn("flex items-center justify-between border-b border-border px-4 py-3", hideTitle && "sr-only")}>
                <h2 id={`${id}-t`} className="text-sm font-semibold">{title}</h2>
              </div>
              {children}
            </motion.div>
          </motion.div>
        )}
      </AnimatePresence>
    </Portal>
  );
}

/* ───────────────────────────── Tables ───────────────────────────── */

/** Horizontally scrollable table frame. Use with plain <table className={tableClass}> markup. */
export function TableWrap({ children, className, label }: { children: React.ReactNode; className?: string; label?: string }) {
  return (
    <div className={cn("overflow-x-auto rounded-xl border border-border bg-surface shadow-xs", className)} role={label ? "region" : undefined} aria-label={label} tabIndex={label ? 0 : undefined}>
      {children}
    </div>
  );
}
export const tableClass =
  "w-full text-sm [&_th]:whitespace-nowrap [&_th]:bg-surface-2 [&_th]:px-4 [&_th]:py-2.5 [&_th]:text-left [&_th]:text-xs [&_th]:font-medium [&_th]:text-muted [&_td]:px-4 [&_td]:py-3 [&_td]:align-top [&_tbody_tr]:border-t [&_tbody_tr]:border-border [&_tbody_tr]:transition-colors [&_tbody_tr:hover]:bg-surface-2/60";

/* ───────────────────────────── Tabs (button semantics kept) ───────────────────────────── */

/** Underline tab bar. Items stay buttons (aria-pressed) so existing selectors and keyboard behaviour keep working. */
export function TabBar<T extends string>({ items, value, onChange, label, layoutId = "tab-underline" }: { items: { value: T; label: React.ReactNode; count?: number }[]; value: T; onChange: (v: T) => void; label: string; layoutId?: string }) {
  return (
    <div className="-mx-1 mb-6 overflow-x-auto border-b border-border" role="group" aria-label={label}>
      <div className="flex gap-1 px-1">
        {items.map((t) => {
          const on = t.value === value;
          return (
            <button key={t.value} type="button" aria-pressed={on} onClick={() => onChange(t.value)}
              className={cn("relative whitespace-nowrap px-3 pb-2.5 pt-2 text-sm font-medium transition-colors", on ? "text-foreground" : "text-muted hover:text-foreground")}>
              {t.label}{t.count != null && <span className="tnum ml-1.5 rounded bg-surface-3 px-1.5 py-px text-xs text-muted">{t.count}</span>}
              {on && <motion.span layoutId={layoutId} className="absolute inset-x-2 -bottom-px h-0.5 rounded-full bg-primary" transition={transitions.layout} />}
            </button>
          );
        })}
      </div>
    </div>
  );
}

/* ───────────────────────────── Tag input ───────────────────────────── */

export function TagInput({ value, onChange, placeholder, id }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string; id?: string }) {
  const [draft, setDraft] = React.useState("");
  const add = () => {
    const parts = draft.split(",").map((s) => s.trim()).filter(Boolean);
    if (parts.length) onChange([...value, ...parts.filter((p) => !value.includes(p))]);
    setDraft("");
  };
  return (
    <div className="min-h-9 rounded-lg border border-border bg-surface px-1.5 py-1 shadow-xs transition-[border-color,box-shadow] focus-within:border-primary focus-within:ring-3 focus-within:ring-primary/20">
      <div className="flex flex-wrap gap-1.5">
        {value.map((t) => (
          <span key={t} className="inline-flex items-center gap-1 rounded-md bg-surface-3 py-0.5 pl-2 pr-1 text-xs font-medium">
            {t}
            <button type="button" aria-label={`Remove ${t}`} className="rounded p-0.5 text-muted hover:bg-surface hover:text-danger" onClick={() => onChange(value.filter((x) => x !== t))}><X className="size-3" /></button>
          </span>
        ))}
        <input
          id={id}
          className="min-w-32 flex-1 bg-transparent px-1 py-0.5 text-sm outline-none placeholder:text-subtle focus-visible:outline-none"
          value={draft}
          placeholder={placeholder}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={(e) => { if (e.key === "Enter" || e.key === ",") { e.preventDefault(); add(); } }}
          onBlur={add}
        />
      </div>
    </div>
  );
}
