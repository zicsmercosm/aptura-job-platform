"use client";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { DemoLogins } from "@/components/demo-logins";
import { PublicHeader } from "@/components/public-header";
import { Button, Card, ErrorBox, Field, Input } from "@/components/ui";
import { api, post } from "@/lib/api";
import { homeFor } from "@/lib/auth";
import { currentRef } from "@/lib/ref";
import type { Me } from "@/lib/types";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const next = params.get("next");
  const notices = useQuery({
    queryKey: ["notices"], enabled: mode === "register",
    queryFn: () => api<Record<string, { version: string; title: string; text: string }>>("/notices"),
  });
  // The acknowledgement is bound to the exact notice versions on screen when the box was ticked: if the notices
  // refresh to new versions, the box unticks and only the versions the person saw are ever sent.
  const shownVersions = notices.data ? Object.entries(notices.data).map(([k, n]) => `${k}:${n.version}`) : null;
  const [informedFor, setInformedFor] = useState<string | null>(null);
  const informed = shownVersions != null && informedFor === shownVersions.join(",");
  const setInformed = (on: boolean) => setInformedFor(on && shownVersions ? shownVersions.join(",") : null);

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setLoading(true);
    setError(null);
    try {
      const body: Record<string, unknown> = Object.fromEntries(f);
      delete body.informed;
      if (mode === "register") { body.acknowledged_notices = informedFor ? informedFor.split(",") : []; body.ref = currentRef(); }
      const me = await post<Me>(`/auth/${mode}`, body);
      qc.clear(); // nothing cached for a previous account survives into this one
      qc.setQueryData(["me"], me);
      const dest = next && next.startsWith("/") ? next : mode === "register" ? "/expert/profile" : homeFor(me);
      router.push(dest);
    } catch (err) {
      setError(err);
      if ((err as { code?: string }).code === "notice_changed") { setInformed(false); qc.invalidateQueries({ queryKey: ["notices"] }); }
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <PublicHeader />
      <main className="mx-auto max-w-md px-4 py-10 sm:py-16">
        <Card className="p-6 sm:p-8">
          <h1 className="text-[22px] font-semibold tracking-tight">{mode === "login" ? "Sign in" : "Create your expert profile"}</h1>
          <p className="mt-1 text-sm text-muted">{mode === "login" ? "Experts and staff use the same sign-in." : "One profile for every job you apply to."}</p>
          <form onSubmit={submit} className="mt-6 space-y-4">
            {mode === "register" && <Field label="Full name" htmlFor="full_name"><Input id="full_name" name="full_name" required minLength={2} autoComplete="name" /></Field>}
            <Field label="Email" htmlFor="email"><Input id="email" name="email" type="email" required autoComplete="email" value={email} onChange={(e) => setEmail(e.target.value)} /></Field>
            <Field label="Password" htmlFor="password" hint={mode === "register" ? "At least 8 characters" : undefined}>
              <Input id="password" name="password" type="password" required minLength={mode === "register" ? 8 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"}
                value={password} onChange={(e) => setPassword(e.target.value)} />
            </Field>
            {mode === "register" && (
              <div className="space-y-2.5 rounded-lg border border-border bg-surface-2/60 p-3 text-sm" data-testid="notices">
                <p className="text-xs font-medium text-muted">Before you continue</p>
                {notices.data ? Object.entries(notices.data).map(([k, n]) => (
                  <details key={k}>
                    <summary className="cursor-pointer font-medium text-foreground hover:text-primary">{n.title} <span className="text-xs text-muted">({n.version})</span></summary>
                    <p className="mt-1 whitespace-pre-line text-muted">{n.text}</p>
                  </details>
                )) : notices.isError ? (
                  <p className="text-danger">Couldn&apos;t load the notices. <button type="button" className="underline" onClick={() => notices.refetch()}>Try again</button></p>
                ) : <p className="text-muted">Loading notices…</p>}
                <label className="flex items-start gap-2">
                  <input type="checkbox" name="informed" required checked={informed} onChange={(e) => setInformed(e.target.checked)} className="mt-0.5 size-4 shrink-0 accent-[var(--primary)]" />
                  <span>I have read the privacy notice and how AI is used. <span className="text-muted">(This records that you were informed. It is not consent.)</span></span>
                </label>
              </div>
            )}
            <ErrorBox error={error} />
            <Button id="auth-submit" className="w-full" loading={loading} type="submit" disabled={mode === "register" && (!informed || !notices.data)}>{mode === "login" ? "Sign in" : "Create profile"}</Button>
          </form>
          <p className="mt-4 text-center text-sm text-muted">
            {mode === "login" ? <>New here? <Link className="text-primary" href={`/register${next ? `?next=${next}` : ""}`}>Create a profile</Link></> :
              <>Already registered? <Link className="text-primary" href={`/login${next ? `?next=${next}` : ""}`}>Sign in</Link></>}
          </p>
        </Card>
        {mode === "login" && (
          <DemoLogins selected={email} onPick={(e, p) => { setEmail(e); setPassword(p); setError(null); document.getElementById("auth-submit")?.focus(); }} />
        )}
      </main>
    </>
  );
}
