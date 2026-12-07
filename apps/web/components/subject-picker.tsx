"use client";
import { useQuery } from "@tanstack/react-query";
import { Check, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { Input } from "@/components/ui";
import { api } from "@/lib/api";

export type Subject = { id: string; label: string; detail: string };

/** Searchable selector for the assistant's subject. Options come from the server; nobody pastes ids. */
export function SubjectPicker({ type, value, onChange }: { type: string; value: Subject | null; onChange: (s: Subject | null) => void }) {
  const [text, setText] = useState("");
  const [q, setQ] = useState("");
  useEffect(() => { const t = setTimeout(() => setQ(text.trim()), 250); return () => clearTimeout(t); }, [text]);
  const opts = useQuery({ queryKey: ["assistant-subjects", type, q], enabled: !!type, queryFn: () => api<Subject[]>(`/ops/assistant/subjects?type=${type}&q=${encodeURIComponent(q)}`), 
    // Keep the previous results while typing, but never show another subject type's items as choices.
    placeholderData: (p, prev) => (prev?.queryKey[1] === type ? p : undefined) });
  if (!type) return null;
  return (
    <div className="space-y-1.5" data-testid="subject-picker">
      <div className="relative">
        <Search className="pointer-events-none absolute left-2.5 top-1/2 size-4 -translate-y-1/2 text-subtle" aria-hidden />
        <Input aria-label="Search items" className="pl-8" placeholder="Search by name" value={text} onChange={(e) => setText(e.target.value)} />
      </div>
      <ul role="listbox" aria-label="Matching items" className="scroll-thin max-h-44 overflow-y-auto rounded-lg border border-border">
        {(opts.data ?? []).length === 0 && <li className="px-3 py-2 text-sm text-muted">{opts.isFetching ? "Searching…" : "No matches"}</li>}
        {(opts.data ?? []).map((o) => (
          <li key={o.id} role="option" aria-selected={value?.id === o.id}>
            <button type="button" onClick={() => onChange(value?.id === o.id ? null : o)}
              className={`flex w-full items-center justify-between gap-2 px-3 py-1.5 text-left text-sm hover:bg-surface-2 ${value?.id === o.id ? "bg-primary-soft" : ""}`}>
              <span className="min-w-0 truncate">{o.label} <span className="text-xs text-muted">{o.detail}</span></span>
              {value?.id === o.id && <Check className="size-4 shrink-0 text-primary" aria-hidden />}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}
