"use client";
import { Plus, Trash2 } from "lucide-react";
import { Button, Card, Field, Input, Select, Textarea } from "@/components/ui";

export type QType = "mcq" | "multi_select" | "short_text" | "long_text" | "numeric" | "url" | "file";
export type EditQ = {
  id: string; type: QType; prompt: string; points: number; required: boolean;
  options: { id: string; text: string }[]; correct: string[]; correct_value: number | null; tolerance: number;
  allowed_types: string[]; rubric: { criterion: string; weight: number; guidance: string }[]; max_words?: number | null;
};

const TYPES: [QType, string][] = [["mcq", "Single choice"], ["multi_select", "Multiple selection"], ["short_text", "Short text"],
  ["long_text", "Long text"], ["numeric", "Numeric"], ["url", "Link (reviewed by a person)"], ["file", "File upload (reviewed by a person)"]];

export const blankQ = (n: number, type: QType = "long_text"): EditQ => ({
  id: `q${n}`, type, prompt: "", points: 5, required: true, options: [{ id: "a", text: "" }, { id: "b", text: "" }], correct: [],
  correct_value: null, tolerance: 0, allowed_types: [], rubric: [{ criterion: "Accuracy", weight: 1, guidance: "" }],
});

export function normaliseQ(q: Partial<EditQ> & { id: string; type: QType; prompt: string }): EditQ {
  return { points: 1, required: false, options: [], correct: [], correct_value: null, tolerance: 0, allowed_types: [], rubric: [], ...q } as EditQ;
}

/** First letter id (a, b, …, then o27, o28 …) not used by an existing option, so ids never collide. */
function nextOptionId(options: { id: string }[]): string {
  const used = new Set(options.map((o) => o.id));
  for (let c = 0; c < 26; c++) { const id = String.fromCharCode(97 + c); if (!used.has(id)) return id; }
  let n = options.length + 1;
  while (used.has(`o${n}`)) n++;
  return `o${n}`;
}

/** Payload the API validates: only the fields each type uses. */
export function toPayload(qs: EditQ[]) {
  return qs.map((q, i) => ({
    id: `q${i + 1}`, type: q.type, prompt: q.prompt, points: Number(q.points) || 1, required: q.required,
    options: q.type === "mcq" || q.type === "multi_select" ? q.options : [],
    correct: q.type === "mcq" || q.type === "multi_select" ? q.correct : [],
    // An empty key stays null (the API rejects it); an explicit 0 stays 0.
    correct_value: q.type === "numeric" && q.correct_value !== null && q.correct_value !== undefined ? Number(q.correct_value) : null, tolerance: q.type === "numeric" ? Number(q.tolerance) || 0 : 0,
    allowed_types: q.type === "file" ? q.allowed_types : [],
    rubric: ["short_text", "long_text", "url", "file"].includes(q.type) ? q.rubric : [],
    max_words: q.type === "short_text" || q.type === "long_text" ? q.max_words ?? null : null,
  }));
}

export function QuestionEditor({ qs, onChange }: { qs: EditQ[]; onChange: (qs: EditQ[]) => void }) {
  const upd = (i: number, p: Partial<EditQ>) => onChange(qs.map((q, j) => (j === i ? { ...q, ...p } : q)));
  return (
    <div className="space-y-3">
      {qs.map((q, i) => (
        <Card key={i} className="space-y-3">
          <div className="flex flex-wrap items-end gap-3">
            <p className="font-medium">Question {i + 1}</p>
            <div className="w-56"><Select aria-label="Type" value={q.type} onChange={(e) => upd(i, { type: e.target.value as QType })}>{TYPES.map(([v, l]) => <option key={v} value={v}>{l}</option>)}</Select></div>
            <div className="w-24"><Input aria-label="Points" type="number" min={1} value={q.points} onChange={(e) => upd(i, { points: Number(e.target.value) })} /></div>
            <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={q.required} onChange={(e) => upd(i, { required: e.target.checked })} /> Required</label>
            <Button type="button" variant="ghost" size="sm" aria-label="Remove question" onClick={() => onChange(qs.filter((_, j) => j !== i))}><Trash2 className="size-4" /></Button>
          </div>
          <Textarea aria-label="Prompt" rows={3} value={q.prompt} onChange={(e) => upd(i, { prompt: e.target.value })} />
          {(q.type === "mcq" || q.type === "multi_select") && (
            <div className="space-y-2">
              {q.options.map((o, k) => (
                <div key={k} className="flex items-center gap-2">
                  <input type={q.type === "mcq" ? "radio" : "checkbox"} aria-label={`Correct ${o.id}`} checked={q.correct.includes(o.id)}
                    onChange={(e) => upd(i, { correct: q.type === "mcq" ? [o.id] : e.target.checked ? [...q.correct, o.id] : q.correct.filter((c) => c !== o.id) })} />
                  <Input aria-label={`Option ${o.id}`} value={o.text} onChange={(e) => upd(i, { options: q.options.map((x, m) => (m === k ? { ...x, text: e.target.value } : x)) })} />
                </div>
              ))}
              <Button type="button" size="sm" variant="secondary" onClick={() => upd(i, { options: [...q.options, { id: nextOptionId(q.options), text: "" }] })}><Plus className="size-4" /> Option</Button>
            </div>
          )}
          {q.type === "numeric" && (
            <div className="grid grid-cols-2 gap-3">
              <Field label="Correct value"><Input type="number" step="any" value={q.correct_value ?? ""} onChange={(e) => upd(i, { correct_value: e.target.value === "" ? null : Number(e.target.value) })} /></Field>
              <Field label="Tolerance (±)"><Input type="number" step="any" min={0} value={q.tolerance} onChange={(e) => upd(i, { tolerance: Number(e.target.value) })} /></Field>
            </div>
          )}
          {q.type === "file" && <Field label="Allowed file types" hint="Comma-separated, e.g. pdf, docx, pptx. Empty = all supported types."><Input value={q.allowed_types.join(", ")} onChange={(e) => upd(i, { allowed_types: e.target.value.split(",").map((t) => t.trim()).filter(Boolean) })} /></Field>}
          {["short_text", "long_text", "url", "file"].includes(q.type) && (
            <div className="space-y-2">
              <p className="text-xs font-medium text-muted">Rubric {q.type === "url" || q.type === "file" ? "(guidance for the human reviewer)" : "(AI suggests scores; a person decides)"}</p>
              {q.rubric.map((r, k) => (
                <div key={k} className="grid grid-cols-[1fr_5rem_2fr_auto] gap-2">
                  <Input aria-label="Criterion" value={r.criterion} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, criterion: e.target.value } : x)) })} />
                  <Input aria-label="Weight" type="number" min={1} value={r.weight} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, weight: Number(e.target.value) } : x)) })} />
                  <Input aria-label="Guidance" value={r.guidance} onChange={(e) => upd(i, { rubric: q.rubric.map((x, m) => (m === k ? { ...x, guidance: e.target.value } : x)) })} />
                  <Button type="button" variant="ghost" size="sm" aria-label="Remove criterion" onClick={() => upd(i, { rubric: q.rubric.filter((_, m) => m !== k) })}><Trash2 className="size-4" /></Button>
                </div>
              ))}
              <Button type="button" size="sm" variant="secondary" onClick={() => upd(i, { rubric: [...q.rubric, { criterion: "", weight: 1, guidance: "" }] })}><Plus className="size-4" /> Criterion</Button>
            </div>
          )}
        </Card>
      ))}
      <Button type="button" variant="secondary" onClick={() => onChange([...qs, blankQ(qs.length + 1)])}><Plus className="size-4" /> Add question</Button>
    </div>
  );
}
