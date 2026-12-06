"use client";
import { useMutation } from "@tanstack/react-query";
import { Bot, CircleAlert, FileText, Lock, MessageCircleQuestion, Send, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, ProcessingDots, transitions } from "@/components/motion";
import { Badge, Button, Textarea } from "@/components/ui";
import { post } from "@/lib/api";

type Answer = {
  mode: "normal" | "restricted"; restriction?: "assessment" | "proposal" | "independent_work" | "restricted_information"; provider: "ai" | "fixture" | "rules"; model?: string | null; answer: string;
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
  const scroller = useRef<HTMLDivElement>(null);
  const launcher = useRef<HTMLButtonElement>(null);
  // On small screens the launcher steps aside while a form field outside the panel has focus (the on-screen
  // keyboard is up and the field must stay visible), and comes back when focus leaves it.
  const [fieldFocused, setFieldFocused] = useState(false);
  useEffect(() => {
    const isField = (el: EventTarget | null) => el instanceof HTMLElement && el.matches("input, textarea, select, [contenteditable=true]") && !el.closest("[data-testid=assistant-panel]");
    const onIn = (e: FocusEvent) => setFieldFocused(isField(e.target));
    const onOut = () => setFieldFocused(false);
    document.addEventListener("focusin", onIn);
    document.addEventListener("focusout", onOut);
    return () => { document.removeEventListener("focusin", onIn); document.removeEventListener("focusout", onOut); };
  }, []);
  const close = () => { setOpen(false); requestAnimationFrame(() => launcher.current?.focus()); };
  useEffect(() => { scroller.current?.scrollTo({ top: scroller.current.scrollHeight, behavior: "smooth" }); }, [turns]);
  const send = (q: string) => { if (q.trim().length >= 2 && !ask.isPending) { ask.mutate(q.trim()); setText(""); } };
  const restrictedText = (a: Answer) => a.restriction === "proposal" ? "Restricted while drafting" : a.restriction === "independent_work" ? "Independent work" : a.restriction === "restricted_information" ? "Can't be shared" : "Restricted during assessment";
  return (
    <>
      <AnimatePresence>
        {!open && (
          <motion.button key="launcher" ref={launcher} type="button" onClick={() => setOpen(true)} data-testid="assistant-open" aria-label="Help"
            initial={{ opacity: 0, scale: 0.9 }} animate={{ opacity: 1, scale: 1 }} exit={{ opacity: 0, scale: 0.9 }} transition={transitions.fast}
            className={`fixed bottom-4 right-4 z-40 flex size-12 items-center justify-center gap-2 rounded-full bg-primary text-sm font-medium text-primary-foreground shadow-pop transition-colors hover:bg-primary-hover sm:bottom-5 sm:right-5 sm:size-auto sm:px-4 sm:py-2.5 ${fieldFocused ? "max-sm:hidden" : ""}`}>
            <MessageCircleQuestion className="size-5" aria-hidden /> <span className="max-sm:sr-only">Help</span>
          </motion.button>
        )}
      </AnimatePresence>
      <AnimatePresence>
        {open && (
          <motion.aside key="panel" role="complementary" aria-label="Help assistant" data-testid="assistant-panel"
            initial={{ opacity: 0, y: 16, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: 12, scale: 0.98 }} transition={transitions.base}
            onKeyDown={(e) => { if (e.key === "Escape") close(); }}
            className="fixed inset-x-0 bottom-0 z-40 flex max-h-[85vh] origin-bottom-right flex-col rounded-t-2xl border border-border bg-surface shadow-pop sm:inset-x-auto sm:bottom-5 sm:right-5 sm:max-h-[min(40rem,80vh)] sm:w-[25rem] sm:rounded-2xl">
            <div className="flex items-start justify-between gap-3 border-b border-border px-4 py-3">
              <div className="flex items-start gap-2.5">
                <span className="mt-0.5 grid size-7 place-items-center rounded-md bg-primary-soft text-primary"><Bot className="size-4" aria-hidden /></span>
                <div><p className="text-sm font-semibold">Help assistant</p><p className="text-xs text-muted">Reads your own records only. It can&apos;t change anything.</p></div>
              </div>
              <button type="button" onClick={close} aria-label="Close" className="rounded-md p-1.5 text-muted hover:bg-surface-3 hover:text-foreground"><X className="size-4" /></button>
            </div>
            <div ref={scroller} className="scroll-thin flex-1 space-y-4 overflow-y-auto px-4 py-4 text-sm" aria-live="polite">
              {turns.length === 0 && (
                <div className="space-y-2">
                  <p className="text-xs font-medium text-muted">Suggested questions</p>
                  {(SUGGESTED[ctx.route_key] ?? SUGGESTED.dashboard).map((q) => (
                    <button key={q} type="button" className="block w-full rounded-lg border border-border px-3 py-2 text-left transition-colors hover:border-primary/50 hover:bg-primary-soft" onClick={() => send(q)}>{q}</button>
                  ))}
                  <p className="pt-2 text-xs leading-relaxed text-muted">During an assessment or while drafting a proposal, the assistant won&apos;t help with the work itself. That rule is enforced by the server on every page.</p>
                </div>
              )}
              {turns.map((t, i) => (
                <div key={i} className="space-y-2">
                  <p className="ml-10 rounded-2xl rounded-br-md bg-primary px-3 py-2 text-primary-foreground">{t.q}</p>
                  {t.error ? <p className="flex items-start gap-1.5 text-danger" role="alert"><CircleAlert className="mt-0.5 size-4 shrink-0" aria-hidden />{t.error} <button type="button" className="font-medium underline" onClick={() => send(t.q)}>Retry</button></p>
                    : !t.a ? <p className="flex items-center gap-2 text-muted">Thinking<ProcessingDots /></p> : (
                    <div className={`mr-6 space-y-2.5 rounded-2xl rounded-bl-md px-3 py-2.5 ${t.a.mode === "restricted" ? "border border-warning-border bg-warning-soft" : "bg-surface-2"}`} data-testid="assistant-answer">
                      {t.a.mode === "restricted" && <p className="flex items-center gap-1.5 text-xs font-medium text-warning"><Lock className="size-3.5" aria-hidden />{t.a.restriction === "restricted_information" ? "This information can't be shared here." : "Help is limited here to keep the work your own."}</p>}
                      <p className="whitespace-pre-line leading-relaxed">{t.a.answer}</p>
                      {t.a.sources.length > 0 && <div className="text-xs text-muted"><p className="mb-1 font-medium">Sources</p><ul className="flex flex-wrap gap-1.5">{t.a.sources.map((s) => <li key={s.id}><Link className="inline-flex items-center gap-1 rounded-md border border-border bg-surface px-2 py-0.5 text-primary hover:underline" href={s.link}><FileText className="size-3" aria-hidden />{s.title}</Link></li>)}</ul></div>}
                      <div className="flex flex-wrap items-center gap-2 border-t border-border/70 pt-2">
                        <Badge tone={t.a.mode === "restricted" ? "warning" : t.a.provider === "ai" ? "info" : "neutral"}>{t.a.mode === "restricted" ? restrictedText(t.a) : t.a.provider === "ai" ? "AI answer" : "Fixture answer (no AI configured)"}</Badge>
                        {t.a.handoff.suggested ? <Link className="text-xs font-medium text-primary hover:underline" href={t.a.handoff.link}>Contact a person</Link>
                          : <Link className="text-xs text-muted hover:underline" href={t.a.handoff.link}>Not helpful? Ask a person</Link>}
                      </div>
                    </div>
                  )}
                </div>
              ))}
            </div>
            <form className="flex items-end gap-2 border-t border-border p-3" onSubmit={(e) => { e.preventDefault(); send(text); }}>
              <Textarea rows={1} className="max-h-32 flex-1 resize-none" aria-label="Message" placeholder="Ask about your applications, hours, projects…" value={text} maxLength={1000} autoFocus
                onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(text); } }} />
              <Button type="submit" size="sm" className="h-9" loading={ask.isPending} aria-label="Send"><Send className="size-4" /></Button>
            </form>
          </motion.aside>
        )}
      </AnimatePresence>
    </>
  );
}
