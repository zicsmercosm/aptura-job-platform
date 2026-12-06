"use client";
import { useMutation } from "@tanstack/react-query";
import { MessageCircleQuestion, Send, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useState } from "react";
import { Badge, Button, Textarea } from "@/components/ui";
import { post } from "@/lib/api";

type Answer = {
  mode: "normal" | "restricted"; restriction?: "assessment" | "proposal" | "independent_work"; provider: "ai" | "fixture" | "rules"; model?: string | null; answer: string;
  sources: { id: string; title: string; link: string }[];
  handoff: { suggested: boolean; category: string | null; link: string };
};
type Turn = { q: string; a?: Answer; error?: string };

// The page is described by a canonical key and, on a project page, the project id. The server checks membership;
// the panel never sends page contents or who the user is.
function routeFor(path: string): { route_key: string; project_id?: string } {
  const m = path.match(/^\/expert\/projects\/([0-9a-f-]{36})/);
  if (m) return { route_key: "project", project_id: m[1] };
  if (path.startsWith("/expert/assessments")) return { route_key: "assessment" };
  if (path.startsWith("/expert/applications")) return { route_key: "applications" };
  if (path.startsWith("/expert/projects")) return { route_key: "projects" };
  if (path.startsWith("/expert/profile")) return { route_key: "profile" };
  if (path.startsWith("/expert/earnings")) return { route_key: "earnings" };
  if (path.startsWith("/expert/support")) return { route_key: "support" };
  return { route_key: "dashboard" };
}

const SUGGESTED: Record<string, string[]> = {
  dashboard: ["What do I need to do next?", "How many hours am I committed next week?"],
  project: ["Where are the instructions?", "How and when am I paid on this project?"],
  applications: ["What's the status of my application?"],
  earnings: ["When will I be paid?"],
};

export function AssistantLauncher() {
  const path = usePathname();
  const [open, setOpen] = useState(false);
  const [text, setText] = useState("");
  const [turns, setTurns] = useState<Turn[]>([]);
  const ctx = routeFor(path);
  const ask = useMutation({
    mutationFn: (q: string) => post<Answer>("/me/assistant", { message: q, ...ctx }),
    onMutate: (q) => setTurns((t) => [...t, { q }]),
    onSuccess: (a) => setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, a } : x))),
    onError: (e) => setTurns((t) => t.map((x, i) => (i === t.length - 1 ? { ...x, error: (e as Error).message } : x))),
  });
  const send = (q: string) => { if (q.trim().length >= 2 && !ask.isPending) { ask.mutate(q.trim()); setText(""); } };
  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} className="fixed bottom-5 right-5 z-40 flex items-center gap-2 rounded-full bg-primary px-4 py-3 text-sm font-medium text-primary-foreground shadow-lg" data-testid="assistant-open">
          <MessageCircleQuestion className="size-5" /> Help
        </button>
      )}
      {open && (
        <aside className="fixed inset-x-0 bottom-0 z-40 flex max-h-[80vh] flex-col rounded-t-2xl border border-border bg-surface shadow-2xl sm:inset-x-auto sm:bottom-5 sm:right-5 sm:w-96 sm:rounded-2xl" aria-label="Help assistant" data-testid="assistant-panel">
          <div className="flex items-center justify-between border-b border-border px-4 py-3">
            <div><p className="font-semibold">Help assistant</p><p className="text-xs text-muted">Reads your own records only. It can&apos;t change anything.</p></div>
            <button onClick={() => setOpen(false)} aria-label="Close"><X className="size-5" /></button>
          </div>
          <div className="flex-1 space-y-4 overflow-y-auto px-4 py-3 text-sm">
            {turns.length === 0 && (SUGGESTED[ctx.route_key] ?? SUGGESTED.dashboard).map((s) => (
              <button key={s} className="block w-full rounded-lg border border-border px-3 py-2 text-left hover:border-primary" onClick={() => send(s)}>{s}</button>
            ))}
            {turns.map((t, i) => (
              <div key={i} className="space-y-2">
                <p className="ml-8 rounded-lg bg-primary/10 px-3 py-2">{t.q}</p>
                {t.error ? <p className="text-danger">{t.error}</p> : !t.a ? <p className="text-muted">Thinking…</p> : (
                  <div className="mr-4 space-y-2 rounded-lg bg-surface-2 px-3 py-2" data-testid="assistant-answer">
                    <p className="whitespace-pre-line">{t.a.answer}</p>
                    {t.a.sources.length > 0 && <p className="text-xs text-muted">Sources: {t.a.sources.map((s, j) => <span key={s.id}>{j > 0 && ", "}<Link className="text-primary hover:underline" href={s.link}>{s.title}</Link></span>)}</p>}
                    <div className="flex flex-wrap items-center gap-2">
                      <Badge tone={t.a.provider === "ai" ? "info" : "neutral"}>{t.a.mode === "restricted" ? (t.a.restriction === "proposal" ? "Restricted while drafting" : t.a.restriction === "independent_work" ? "Independent work" : "Restricted during assessment") : t.a.provider === "ai" ? "AI answer" : "Fixture answer (no AI configured)"}</Badge>
                      {t.a.handoff.suggested ? <Link className="text-xs font-medium text-primary hover:underline" href={t.a.handoff.link}>Contact a person</Link>
                        : <Link className="text-xs text-muted hover:underline" href={t.a.handoff.link}>Not helpful? Ask a person</Link>}
                    </div>
                  </div>
                )}
              </div>
            ))}
          </div>
          <form className="flex gap-2 border-t border-border p-3" onSubmit={(e) => { e.preventDefault(); send(text); }}>
            <Textarea rows={1} className="flex-1 resize-none" placeholder="Ask about your applications, hours, projects…" value={text} maxLength={1000}
              onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
            <Button type="submit" size="sm" loading={ask.isPending} aria-label="Send"><Send className="size-4" /></Button>
          </form>
        </aside>
      )}
    </>
  );
}
