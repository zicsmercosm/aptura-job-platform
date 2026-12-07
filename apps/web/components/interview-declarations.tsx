"use client";

/** Project declarations an interview asks for before it starts (a project policy that covers interviews). The expert
 * ticks each one; Start sends the ticked keys and the server refuses to start until every one is confirmed. */
export type InterviewDeclaration = { key: string; text: string; policy_id: string; declared: boolean };

export function InterviewDeclarations({ items, ticked, onChange }: { items: InterviewDeclaration[]; ticked: string[]; onChange: (keys: string[]) => void }) {
  const open = items.filter((d) => !d.declared);
  if (open.length === 0) return null;
  return (
    <fieldset className="space-y-2 rounded-lg border border-border p-3 text-sm" data-testid="interview-declarations">
      <legend className="px-1 font-medium">Before you start, confirm the project&apos;s declarations</legend>
      {open.map((d) => (
        <label key={d.key} className="flex items-start gap-2">
          <input type="checkbox" className="mt-0.5 size-4 accent-[var(--primary)]" checked={ticked.includes(d.key)}
            onChange={(e) => onChange(e.target.checked ? [...ticked, d.key] : ticked.filter((k) => k !== d.key))} />
          <span>{d.text}</span>
        </label>
      ))}
    </fieldset>
  );
}

export function allTicked(items: InterviewDeclaration[] | undefined, ticked: string[]) {
  return (items ?? []).every((d) => d.declared || ticked.includes(d.key));
}
