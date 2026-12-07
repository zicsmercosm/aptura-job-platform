"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useTheme } from "next-themes";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { FadeIn, setMotionPreference } from "@/components/motion";
import { Badge, Button, Card, ErrorBox, Field, Input, PageHeader, PageSkeleton, SectionHeader, Select } from "@/components/ui";
import { api, post, put } from "@/lib/api";
import { dateTime, setDisplayTimeZone } from "@/lib/format";

type Account = { id: string; email: string; full_name: string; roles: string[]; timezone: string | null; theme: "system" | "light" | "dark";
  reduced_motion: "system" | "reduce" | "full"; notifications: { muted: string[]; kinds: string[] }; password_changed_at: string | null; role_note: string };

const KIND_LABELS: Record<string, string> = {
  application_: "New applications and applications ready for review", attempt_review: "Assessment answers to grade", interview_submitted: "Interviews submitted",
  invite_response: "Project invitation responses", membership_ready: "Experts ready for assignment", support_request: "Support requests",
  integrity_: "Integrity responses", staffing_offer_: "Staffing offer responses", availability_review: "Availability changes to review",
  identity_review: "Identity documents to verify", offer_response: "Offer responses", proposal_submitted: "Proposals submitted",
  msa_signed: "Agreements signed", pilot_feedback: "Pilot feedback",
};
const ZONES = typeof Intl !== "undefined" && "supportedValuesOf" in Intl ? (Intl as unknown as { supportedValuesOf: (k: string) => string[] }).supportedValuesOf("timeZone") : ["Europe/London", "UTC"];

export default function Settings() {
  const qc = useQueryClient();
  const { theme, setTheme } = useTheme();
  const q = useQuery({ queryKey: ["account"], queryFn: () => api<Account>("/auth/account") });
  const [a, setA] = useState<Account | null>(null);
  useEffect(() => {
    if (q.data && !a) {
      // Opening Settings never changes how the app looks: the form shows the theme in use now (the header toggle may
      // have changed it since the account was saved), and only Save applies the form's choice.
      const current = theme === "light" || theme === "dark" || theme === "system" ? theme : q.data.theme;
      setA({ ...q.data, theme: current });
      setMotionPreference(q.data.reduced_motion);
      setDisplayTimeZone(q.data.timezone);
    }
  }, [q.data]); // eslint-disable-line react-hooks/exhaustive-deps
  const save = useMutation({
    mutationFn: () => put<Account>("/auth/account", { full_name: a!.full_name, timezone: a!.timezone || null, theme: a!.theme, reduced_motion: a!.reduced_motion, notifications: { muted: a!.notifications.muted } }),
    onSuccess: (n) => { setA(n); qc.setQueryData(["account"], n); qc.invalidateQueries({ queryKey: ["me"] }); setTheme(n.theme); setMotionPreference(n.reduced_motion); setDisplayTimeZone(n.timezone); toast.success("Settings saved"); },
  });
  const [pw, setPw] = useState({ current_password: "", new_password: "", confirm: "" });
  const changePw = useMutation({
    mutationFn: () => post<{ other_sessions_signed_out: number }>("/auth/password", { current_password: pw.current_password, new_password: pw.new_password }),
    onSuccess: (r) => { setPw({ current_password: "", new_password: "", confirm: "" }); toast.success("Password changed", { description: `${r.other_sessions_signed_out} other session(s) signed out.` }); q.refetch(); },
  });
  if (q.error && !a) return <div className="space-y-3"><ErrorBox error={q.error} /><Button variant="secondary" onClick={() => q.refetch()}>Try again</Button></div>;
  if (q.isLoading || !a) return <PageSkeleton label="Loading settings" rows={3} />;
  const muted = new Set(a.notifications.muted);
  return (
    <>
      <PageHeader title="Settings" subtitle="Your profile, appearance and notifications." />
      <FadeIn className="grid gap-6 lg:grid-cols-2">
        <Card className="space-y-4">
          <SectionHeader as="h2" title="Profile" />
          <Field label="Full name" htmlFor="s-name"><Input id="s-name" value={a.full_name} onChange={(e) => setA({ ...a, full_name: e.target.value })} /></Field>
          <Field label="Email" htmlFor="s-email" hint="Email changes need verification and aren't available here."><Input id="s-email" value={a.email} disabled /></Field>
          <div><p className="text-sm font-medium">Roles</p><p className="mt-1 flex flex-wrap gap-1">{a.roles.map((r) => <Badge key={r}>{r}</Badge>)}</p><p className="mt-1 text-xs text-muted">{a.role_note}</p></div>
          <Field label="Time zone" htmlFor="s-tz" hint="Used to show times to you. Operational weeks still run in Europe/London.">
            <Select id="s-tz" value={a.timezone ?? ""} onChange={(e) => setA({ ...a, timezone: e.target.value || null })}>
              <option value="">Use my browser&apos;s time zone</option>{ZONES.map((z) => <option key={z} value={z}>{z}</option>)}
            </Select>
          </Field>
        </Card>
        <Card className="space-y-4">
          <SectionHeader as="h2" title="Appearance" />
          <Field label="Theme" htmlFor="s-theme"><Select id="s-theme" value={a.theme} onChange={(e) => setA({ ...a, theme: e.target.value as Account["theme"] })}>
            <option value="system">Match my system</option><option value="light">Light</option><option value="dark">Dark</option></Select></Field>
          <Field label="Motion" htmlFor="s-motion" hint="Reduce removes movement from transitions; content still appears."><Select id="s-motion" value={a.reduced_motion} onChange={(e) => setA({ ...a, reduced_motion: e.target.value as Account["reduced_motion"] })}>
            <option value="system">Match my system</option><option value="reduce">Reduce motion</option><option value="full">Full motion</option></Select></Field>
        </Card>
        <Card className="space-y-3">
          <SectionHeader as="h2" title="Notifications" description="In-app notifications in the bell. Email delivery isn't configured in this environment." />
          <ul className="space-y-1.5 text-sm">
            {a.notifications.kinds.map((k) => (
              <li key={k}><label className="flex items-center gap-2"><input type="checkbox" checked={!muted.has(k)}
                onChange={(e) => setA({ ...a, notifications: { ...a.notifications, muted: e.target.checked ? a.notifications.muted.filter((x) => x !== k) : [...a.notifications.muted, k] } })} />{KIND_LABELS[k] ?? k}</label></li>
            ))}
          </ul>
        </Card>
        <Card className="space-y-3">
          <SectionHeader as="h2" title="Password" description={a.password_changed_at ? `Last changed ${dateTime(a.password_changed_at)}` : "At least 12 characters. Other sessions are signed out."} />
          <form className="space-y-3" onSubmit={(e) => { e.preventDefault(); changePw.mutate(); }}>
            <Field label="Current password" htmlFor="pw-cur"><Input id="pw-cur" type="password" autoComplete="current-password" value={pw.current_password} onChange={(e) => setPw({ ...pw, current_password: e.target.value })} /></Field>
            <Field label="New password" htmlFor="pw-new"><Input id="pw-new" type="password" autoComplete="new-password" minLength={12} value={pw.new_password} onChange={(e) => setPw({ ...pw, new_password: e.target.value })} /></Field>
            <Field label="Repeat new password" htmlFor="pw-rep" error={pw.confirm && pw.confirm !== pw.new_password ? "Passwords don't match" : undefined}>
              <Input id="pw-rep" type="password" autoComplete="new-password" value={pw.confirm} onChange={(e) => setPw({ ...pw, confirm: e.target.value })} /></Field>
            <ErrorBox error={changePw.error} />
            <Button type="submit" variant="secondary" loading={changePw.isPending} disabled={!pw.current_password || pw.new_password.length < 12 || pw.new_password !== pw.confirm}>Change password</Button>
          </form>
        </Card>
      </FadeIn>
      <div className="mt-6 flex justify-end gap-2"><ErrorBox error={save.error} /><Button loading={save.isPending} disabled={a.full_name.trim().length < 2} onClick={() => save.mutate()}>Save settings</Button></div>
    </>
  );
}
