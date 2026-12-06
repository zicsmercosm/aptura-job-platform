"use client";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell } from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import { api, post } from "@/lib/api";
import { dateTime } from "@/lib/format";

type N = { id: string; title: string; body: string; link: string | null; read_at: string | null; created_at: string };

export function NotificationsBell() {
  const [open, setOpen] = useState(false);
  const ref = useRef<HTMLDivElement>(null);
  const qc = useQueryClient();
  const { data } = useQuery({
    queryKey: ["notifications"],
    queryFn: () => api<{ unread: number; items: N[] }>("/me/notifications"),
    refetchInterval: 5_000,
  });
  const readAll = useMutation({ mutationFn: () => post("/me/notifications/read-all"), onSuccess: () => qc.invalidateQueries({ queryKey: ["notifications"] }) });
  useEffect(() => {
    const close = (e: MouseEvent) => ref.current && !ref.current.contains(e.target as Node) && setOpen(false);
    document.addEventListener("mousedown", close);
    return () => document.removeEventListener("mousedown", close);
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
      <button aria-label={`Notifications (${unread} unread)`} onClick={() => setOpen(!open)} className="relative rounded-lg p-2 hover:bg-surface-2">
        <Bell className="size-5" />
        {unread > 0 && <span className="absolute -right-0.5 -top-0.5 grid min-w-5 place-items-center rounded-full bg-danger px-1 text-[10px] font-bold text-white">{unread}</span>}
      </button>
      {open && (
        <div className="absolute right-0 z-40 mt-2 w-80 rounded-xl border border-border bg-surface shadow-lg">
          <div className="flex items-center justify-between border-b border-border px-4 py-2">
            <span className="text-sm font-semibold">Notifications</span>
            {unread > 0 && <button className="text-xs text-primary" onClick={() => readAll.mutate()}>Mark all read</button>}
          </div>
          <ul className="max-h-96 overflow-y-auto">
            {(data?.items ?? []).length === 0 && <li className="p-4 text-sm text-muted">Nothing yet.</li>}
            {data?.items.map((n) => (
              <li key={n.id} className={n.read_at ? "opacity-70" : ""}>
                <Link href={n.link ?? "#"} onClick={() => setOpen(false)} className="block border-b border-border px-4 py-3 hover:bg-surface-2">
                  <p className="text-sm font-medium">{!n.read_at && <span className="mr-1.5 inline-block size-2 rounded-full bg-primary" />}{n.title}</p>
                  {n.body && <p className="mt-0.5 text-xs text-muted">{n.body}</p>}
                  <p className="mt-1 text-[11px] text-muted">{dateTime(n.created_at)}</p>
                </Link>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
