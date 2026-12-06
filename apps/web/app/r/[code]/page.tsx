"use client";
import { useRouter } from "next/navigation";
import { use, useEffect, useState } from "react";
import { PublicHeader } from "@/components/public-header";
import { Card, LinkButton, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import { saveRef, visitorId } from "@/lib/ref";

type Resolved = { code: string; channel: string; job_id: string | null; requires_sign_in: boolean };

export default function LinkLanding({ params }: { params: Promise<{ code: string }> }) {
  const { code } = use(params);
  const router = useRouter();
  const [state, setState] = useState<"loading" | "invalid" | "sign_in" | "general">("loading");
  useEffect(() => {
    api<Resolved>(`/links/${encodeURIComponent(code)}`, { headers: { "X-Visitor-Id": visitorId() } })
      .then((r) => {
        saveRef(r.code);
        if (r.job_id) router.replace(`/jobs/${r.job_id}`);
        else setState(r.requires_sign_in ? "sign_in" : "general");
      })
      .catch(() => setState("invalid"));
  }, [code, router]);
  return (
    <>
      <PublicHeader />
      <main className="mx-auto max-w-md px-4 py-12">
        {state === "loading" ? <Spinner /> : (
          <Card className="space-y-3 text-center">
            {state === "invalid" && <p>This link has expired or isn&apos;t valid. You can still browse open work.</p>}
            {state === "sign_in" && <p>This opportunity is for existing Aptura experts. Sign in to see whether it&apos;s open to you.</p>}
            {state === "general" && <p>Welcome to Aptura. Create a profile once and use it for every role.</p>}
            <div className="flex justify-center gap-2">
              {state === "sign_in" ? <LinkButton href={`/login?next=${encodeURIComponent(`/r/${code}`)}`}>Sign in</LinkButton> : <LinkButton href="/register">Create a profile</LinkButton>}
              <LinkButton variant="secondary" href="/">Browse work</LinkButton>
            </div>
          </Card>
        )}
      </main>
    </>
  );
}
