"use client";
import { useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";
import { PublicHeader } from "@/components/public-header";
import { Button, Card, ErrorBox, Field, Input } from "@/components/ui";
import { post } from "@/lib/api";
import { homeFor } from "@/lib/auth";
import type { Me } from "@/lib/types";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const router = useRouter();
  const params = useSearchParams();
  const qc = useQueryClient();
  const [error, setError] = useState<unknown>(null);
  const [loading, setLoading] = useState(false);
  const next = params.get("next");

  async function submit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const f = new FormData(e.currentTarget);
    setLoading(true);
    setError(null);
    try {
      const me = await post<Me>(`/auth/${mode}`, Object.fromEntries(f));
      qc.setQueryData(["me"], me);
      const dest = next && next.startsWith("/") ? next : mode === "register" ? "/expert/profile" : homeFor(me);
      router.push(dest);
    } catch (err) {
      setError(err);
    } finally {
      setLoading(false);
    }
  }

  return (
    <>
      <PublicHeader />
      <main className="mx-auto max-w-md px-4 py-12">
        <Card>
          <h1 className="text-xl font-semibold">{mode === "login" ? "Sign in" : "Create your expert profile"}</h1>
          <p className="mt-1 text-sm text-muted">{mode === "login" ? "Experts and staff use the same sign-in." : "One profile for every job you apply to."}</p>
          <form onSubmit={submit} className="mt-6 space-y-4">
            {mode === "register" && <Field label="Full name" htmlFor="full_name"><Input id="full_name" name="full_name" required minLength={2} autoComplete="name" /></Field>}
            <Field label="Email" htmlFor="email"><Input id="email" name="email" type="email" required autoComplete="email" /></Field>
            <Field label="Password" htmlFor="password" hint={mode === "register" ? "At least 8 characters" : undefined}>
              <Input id="password" name="password" type="password" required minLength={mode === "register" ? 8 : 1} autoComplete={mode === "login" ? "current-password" : "new-password"} />
            </Field>
            <ErrorBox error={error} />
            <Button className="w-full" loading={loading} type="submit">{mode === "login" ? "Sign in" : "Create profile"}</Button>
          </form>
          <p className="mt-4 text-center text-sm text-muted">
            {mode === "login" ? <>New here? <Link className="text-primary" href={`/register${next ? `?next=${next}` : ""}`}>Create a profile</Link></> :
              <>Already registered? <Link className="text-primary" href={`/login${next ? `?next=${next}` : ""}`}>Sign in</Link></>}
          </p>
        </Card>
        {mode === "login" && (
          <Card className="mt-4 text-sm">
            <p className="font-medium">Demo accounts</p>
            <p className="mt-1 text-muted">Ops: <code>ops@aptura.dev</code> · Expert: <code>maya.chen@example.com</code> · password <code>demo1234</code></p>
          </Card>
        )}
      </main>
    </>
  );
}
