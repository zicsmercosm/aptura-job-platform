"use client";
import { FindingList, Input, Textarea } from "@/components/ui";
import type { Answer, Finding, FormField } from "@/lib/proposals";

/** Renders one typed proposal field. Structure comes from the form schema; nothing in it is executed. */
export function ProposalField({ f, value, onChange, prefilled, findings, disabled }: {
  f: FormField; value: Answer | undefined; onChange: (v: Answer) => void; prefilled?: boolean; findings?: Finding[]; disabled?: boolean;
}) {
  const id = `field-${f.id}`;
  const select = f.type === "single_select" || f.type === "multi_select";
  const words = typeof value === "string" ? value.trim().split(/\s+/).filter(Boolean).length : 0;
  return (
    <div className="space-y-1.5">
      <label id={`${id}-label`} htmlFor={select ? undefined : id} className="block text-sm font-medium">{f.label}{f.required && <span className="text-danger"> *</span>}
        {prefilled && <span className="ml-2 text-xs font-normal text-muted">(from your profile, edit if needed)</span>}</label>
      {f.help && <p className="text-xs text-muted">{f.help}</p>}
      {f.type === "short_text" && <Input id={id} disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />}
      {f.type === "long_text" && (
        <>
          <Textarea id={id} rows={7} disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />
          {f.max_words && <p className={`text-xs ${words > f.max_words ? "text-danger" : "text-muted"}`}>{words} / {f.max_words} words</p>}
        </>
      )}
      {f.type === "numeric" && <Input id={id} type="number" step="any" disabled={disabled} min={f.min ?? undefined} max={f.max ?? undefined}
        value={value === null || value === undefined ? "" : String(value)} onChange={(e) => onChange(e.target.value === "" ? null : Number(e.target.value))} />}
      {f.type === "url" && <Input id={id} type="url" placeholder="https://" disabled={disabled} value={(value as string) ?? ""} onChange={(e) => onChange(e.target.value)} />}
      {f.type === "single_select" && (
        <div role="radiogroup" aria-labelledby={`${id}-label`} className="space-y-1">
          {f.options?.map((o) => (
            <label key={o.id} className="flex items-center gap-2 text-sm">
              <input type="radio" name={id} disabled={disabled} checked={value === o.id} onChange={() => onChange(o.id)} /> {o.text}
            </label>
          ))}
        </div>
      )}
      {f.type === "multi_select" && (
        <div role="group" aria-labelledby={`${id}-label`} className="space-y-1">
          {f.options?.map((o) => {
            const cur = Array.isArray(value) ? value : [];
            return (
              <label key={o.id} className="flex items-center gap-2 text-sm">
                <input type="checkbox" disabled={disabled} checked={cur.includes(o.id)} onChange={(e) => onChange(e.target.checked ? [...cur, o.id] : cur.filter((x) => x !== o.id))} /> {o.text}
              </label>
            );
          })}
        </div>
      )}
      {findings && <FindingList findings={findings} />}
    </div>
  );
}

export function answerText(f: FormField, v: Answer | undefined): string {
  if (v === null || v === undefined || v === "" || (Array.isArray(v) && !v.length)) return "—";
  if (f.type === "single_select") return f.options?.find((o) => o.id === v)?.text ?? String(v);
  if (f.type === "multi_select" && Array.isArray(v)) return v.map((x) => f.options?.find((o) => o.id === x)?.text ?? x).join(", ");
  return String(v);
}
