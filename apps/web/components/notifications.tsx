"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, BellOff } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { AnimatePresence, motion, transitions } from "@/components/motion";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type N = { id: string; title: string; body: string; link: string | null; read_at: string | null; created_at: string };

export function NotificationsBell() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const bell = useRef<HTMLButtonElement>(null);
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<{ unread: number; items: N[] }>("/me/notifications"),
    refetchInterval: 5_000,
  });
  const readAll = useMutation({ mutationFn: () => post("/me/notifications/read-all"), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    const esc = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || !ref.current) return;
      // Only when the panel is open: return focus to the bell so keyboard users aren't dropped at the page top.
      if (ref.current.querySelector("[data-notifications-panel]")) { setOpen(false); bell.current?.focus(); }
    };
    document.addEventListener("mousedown", close);
    document.addEventListener("keydown", esc);
    return () => { document.removeEventListener("mousedown", close); document.removeEventListener("keydown", esc); };
  }, []);
  // Any new notification means something changed elsewhere: refresh visible data.
  const unread = data?.unread ?? 0;
  const prev = useRef(unread);
  useEffect(() => {
    if (unread > prev.current) qc.invalidateQueries({ predicate: (q) => !["notifications", "me"].includes(q.queryKey[0] as string) });
    prev.current = unread;
  }, [unread, qc]);

  return (
    <div className="relative" ref={ref}>
      <button ref={bell} type="button" aria-label={`Notifications (${unread} unread)`} aria-expanded={open} aria-haspopup="true" onClick={() => setOpen(!open)}
        className="relative grid size-9 place-items-center rounded-md text-muted transition-colors hover:bg-surface-3 hover:text-foreground">
        <Bell className="size-[18px]" aria-hidden />
        {unread > 0 && <span className="tnum absolute right-0.5 top-0.5 grid h-4 min-w-4 place-items-center rounded-full bg-danger px-1 text-[10px] font-semibold leading-none text-white ring-2 ring-background dark:text-background" aria-hidden>{unread > 99 ? "99+" : unread}</span>}
      </button>
      <AnimatePresence>
        {open && (
          <motion.div key="panel" data-notifications-panel initial={{ opacity: 0, y: -4, scale: 0.98 }} animate={{ opacity: 1, y: 0, scale: 1 }} exit={{ opacity: 0, y: -4, scale: 0.98 }} transition={transitions.fast}
            className="fixed inset-x-3 top-16 z-40 origin-top sm:absolute sm:inset-x-auto sm:right-0 sm:top-auto sm:mt-2 sm:w-[22rem] sm:origin-top-right overflow-hidden rounded-xl border border-border bg-surface shadow-pop">
            <div className="flex items-center justify-between border-b border-border px-4 py-2.5">
              <span className="text-sm font-semibold">Notifications</span>
              {unread > 0 && <button type="button" className="text-xs font-medium text-primary hover:underline" onClick={() => readAll.mutate()}>Mark all read</button>}
            </div>
            <ul className="scroll-thin max-h-[min(24rem,70vh)] overflow-y-auto">
              {(data?.items ?? []).length === 0 && <li className="flex flex-col items-center gap-2 px-4 py-8 text-sm text-muted"><BellOff className="size-5" aria-hidden />Nothing yet.</li>}
              {data?.items.map((n) => (
                <li key={n.id}>
                  <Link href={n.link ?? "#"} onClick={() => setOpen(false)} className="flex gap-3 border-b border-border px-4 py-3 transition-colors last:border-0 hover:bg-surface-2">
                    <span className={`mt-1.5 size-2 shrink-0 rounded-full ${n.read_at ? "bg-transparent" : "bg-primary"}`} aria-hidden />
                    <span className="min-w-0">
                      <span className={`block text-sm ${n.read_at ? "text-muted" : "font-medium text-foreground"}`}>{!n.read_at && <span className="sr-only">Unread: </span>}{n.title}</span>
                      {n.body && <span className="mt-0.5 block text-xs leading-relaxed text-muted">{n.body}</span>}
                      <span className="tnum mt-1 block text-[11px] text-subtle">{dateTime(n.created_at)}</span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </motion.div>
        )}
      </AnimatePresence>
    </div>
  );
}
