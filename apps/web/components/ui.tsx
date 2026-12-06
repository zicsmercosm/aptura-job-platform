"use client";
import { Loader2 } from "lucide-react";
import Link from "next/link";
import * as React from "react";
import { cn } from "@/lib/cn";

type ButtonProps = React.ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger" | "success";
  size?: "sm" | "md";
  loading?: boolean;
};

const variants = {
  primary: "bg-primary text-primary-foreground hover:opacity-90",
  secondary: "bg-surface border border-border hover:bg-surface-2",
  ghost: "hover:bg-surface-2",
  danger: "bg-danger text-white hover:opacity-90",
  success: "bg-success text-white hover:opacity-90",
};

export function Button({ variant = "primary", size = "md", loading, className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-lg font-medium transition disabled:opacity-50 disabled:cursor-not-allowed",
        size === "sm" ? "h-8 px-3 text-sm" : "h-10 px-4 text-sm",
        variants[variant],
        className,
      )}
      disabled={disabled || loading}
      {...rest}
    >
      {loading && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function LinkButton({ href, variant = "primary", size = "md", className, children }: { href: string; variant?: ButtonProps["variant"]; size?: "sm" | "md"; className?: string; children: React.ReactNode }) {
  return (
    <Link href={href} className={cn("inline-flex items-center justify-center gap-2 rounded-lg font-medium transition", size === "sm" ? "h-8 px-3 text-sm" : "h-10 px-4 text-sm", variants[variant], className)}>
      {children}
    </Link>
  );
}

export const Input = React.forwardRef<HTMLInputElement, React.InputHTMLAttributes<HTMLInputElement>>(function Input({ className, ...rest }, ref) {
  return <input ref={ref} className={cn("h-10 w-full rounded-lg border border-border bg-surface px-3 text-sm placeholder:text-muted", className)} {...rest} />;
});

export const Textarea = React.forwardRef<HTMLTextAreaElement, React.TextareaHTMLAttributes<HTMLTextAreaElement>>(function Textarea({ className, ...rest }, ref) {
  return <textarea ref={ref} className={cn("w-full rounded-lg border border-border bg-surface px-3 py-2 text-sm placeholder:text-muted", className)} {...rest} />;
});

export function Select({ className, ...rest }: React.SelectHTMLAttributes<HTMLSelectElement>) {
  return <select className={cn("h-10 w-full rounded-lg border border-border bg-surface px-3 text-sm", className)} {...rest} />;
}

export function Field({ label, hint, children, htmlFor }: { label: string; hint?: string; children: React.ReactNode; htmlFor?: string }) {
  return (
    <div className="space-y-1.5">
      <label htmlFor={htmlFor} className="block text-sm font-medium">{label}</label>
      {children}
      {hint && <p className="text-xs text-muted">{hint}</p>}
    </div>
  );
}

export function Card({ className, children, ...rest }: React.HTMLAttributes<HTMLDivElement>) {
  return <div className={cn("rounded-xl border border-border bg-surface p-5", className)} {...rest}>{children}</div>;
}

export function PageHeader({ title, subtitle, actions }: { title: string; subtitle?: React.ReactNode; actions?: React.ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-start justify-between gap-4">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-muted">{subtitle}</p>}
      </div>
      {actions && <div className="flex gap-2">{actions}</div>}
    </div>
  );
}

const tones = {
  neutral: "bg-surface-2 text-foreground",
  info: "bg-info-soft text-primary",
  success: "bg-success-soft text-success",
  warning: "bg-warning-soft text-warning",
  danger: "bg-danger-soft text-danger",
};

export function Badge({ tone = "neutral", children, className }: { tone?: keyof typeof tones; children: React.ReactNode; className?: string }) {
  return <span className={cn("inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium whitespace-nowrap", tones[tone], className)}>{children}</span>;
}

const STATUS_TONES: Record<string, keyof typeof tones> = {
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

export function StatusBadge({ status }: { status: string }) {
  return <Badge tone={STATUS_TONES[status] ?? "neutral"}>{STATUS_TEXT[status] ?? status.replaceAll("_", " ").replace(/^\w/, (c) => c.toUpperCase())}</Badge>;
}

export function Spinner({ label = "Loading" }: { label?: string }) {
  return (
    <div className="flex items-center gap-2 py-10 text-sm text-muted" role="status">
      <Loader2 className="size-4 animate-spin" /> {label}…
    </div>
  );
}

export function Empty({ title, children, action }: { title: string; children?: React.ReactNode; action?: React.ReactNode }) {
  return (
    <div className="rounded-xl border border-dashed border-border p-10 text-center">
      <p className="font-medium">{title}</p>
      {children && <div className="mt-1 text-sm text-muted">{children}</div>}
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

type FindingLike = { code: string; policy_id: string; policy_version: string; severity: string; field: string | null; explanation: string; resolution: string };
const SEVERITY: Record<string, { label: string; tone: keyof typeof tones }> = {
  blocked: { label: "Blocked", tone: "danger" }, human_review: { label: "Needs human review", tone: "warning" },
  warning: { label: "Warning", tone: "warning" },
};

/** Structured compliance findings: what is wrong, which policy (and version) says so, and how to fix it. */
export function FindingList({ findings }: { findings: FindingLike[] }) {
  if (!findings.length) return null;
  return (
    <ul className="mt-2 space-y-1.5">
      {findings.map((f, i) => (
        <li key={f.code + (f.field ?? "") + i} className="rounded-md bg-surface/60 p-2 text-foreground">
          <div className="flex flex-wrap items-center gap-2">
            <Badge tone={SEVERITY[f.severity]?.tone ?? "neutral"}>{SEVERITY[f.severity]?.label ?? f.severity}</Badge>
            <span>{f.explanation}</span>
          </div>
          <p className="mt-1 text-xs text-muted">Fix: {f.resolution} · Policy {f.policy_id} v{f.policy_version} · <code>{f.code}</code></p>
        </li>
      ))}
    </ul>
  );
}

export function ErrorBox({ error }: { error: unknown }) {
  if (!error) return null;
  const e = error as { message?: string; blockedBy?: { code: string; message: string }[]; findings?: FindingLike[] };
  return (
    <div role="alert" className="rounded-lg border border-danger/30 bg-danger-soft p-3 text-sm text-danger">
      <p className="font-medium">{e.message ?? "Something went wrong"}</p>
      {e.blockedBy && e.blockedBy.length > 0 && (
        <ul className="mt-1 list-disc pl-5">{e.blockedBy.map((b) => <li key={b.code + b.message}>{b.message}</li>)}</ul>
      )}
      {e.findings && <FindingList findings={e.findings} />}
    </div>
  );
}

export type Declaration = { key: string; id: string; policy_id: string; policy_version: string; text: string };

/** Required declarations as checkboxes. Each names the policy and version it belongs to. */
export function DeclarationChecklist({ items, checked, onChange }: { items: Declaration[]; checked: string[]; onChange: (keys: string[]) => void }) {
  if (!items.length) return null;
  return (
    <fieldset className="space-y-2">
      <legend className="mb-1 text-sm font-medium">Declarations</legend>
      {items.map((d) => (
        <label key={d.key} className="flex items-start gap-3 rounded-lg border border-border p-3 text-sm">
          <input type="checkbox" className="mt-0.5" checked={checked.includes(d.key)} aria-label={d.text}
            onChange={(e) => onChange(e.target.checked ? [...checked, d.key] : checked.filter((k) => k !== d.key))} />
          <span>{d.text}<span className="mt-0.5 block text-xs text-muted">{d.policy_id} · version {d.policy_version}</span></span>
        </label>
      ))}
    </fieldset>
  );
}

export function Modal({ open, onClose, title, children }: { open: boolean; onClose: () => void; title: string; children: React.ReactNode }) {
  React.useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    if (open) window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);
  if (!open) return null;
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-black/40 p-4 pt-[8vh]" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" aria-label={title} className="w-full max-w-lg rounded-xl border border-border bg-surface p-6 shadow-xl" onMouseDown={(e) => e.stopPropagation()}>
        <h2 className="mb-4 text-lg font-semibold">{title}</h2>
        {children}
      </div>
    </div>
  );
}

export function TagInput({ value, onChange, placeholder, id }: { value: string[]; onChange: (v: string[]) => void; placeholder?: string; id?: string }) {
  const [draft, setDraft] = React.useState("");
  const add = () => {
    const parts = draft.split(",").map((s) => s.trim()).filter(Boolean);
    if (parts.length) onChange([...value, ...parts.filter((p) => !value.includes(p))]);
    setDraft("");
  };
  return (
    <div className="rounded-lg border border-border bg-surface p-1.5">
      <div className="flex flex-wrap gap-1.5">
        {value.map((t) => (
          <span key={t} className="inline-flex items-center gap-1 rounded-md bg-surface-2 px-2 py-1 text-xs">
            {t}
            <button type="button" aria-label={`Remove ${t}`} className="text-muted hover:text-danger" onClick={() => onChange(value.filter((x) => x !== t))}>×</button>
          </span>
        ))}
        <input
          id={id}
          className="min-w-32 flex-1 bg-transparent px-1 py-1 text-sm outline-none"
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
