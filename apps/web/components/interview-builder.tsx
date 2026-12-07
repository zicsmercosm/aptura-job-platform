"use client";
import { ArrowDown, ArrowUp, Plus, Trash2 } from "lucide-react";
import { AnimatePresence, motion, transitions } from "@/components/motion";
import { Button, Field, Input, Select, TagInput, Textarea } from "@/components/ui";
import { QUESTION_TYPES, type LibQuestion, type RubricItem, type VersionBody } from "@/lib/interviews";

const nextId = (qs: LibQuestion[]) => { let n = qs.length + 1; while (qs.some((q) => q.id === `q${n}`)) n++; return `q${n}`; };
const move = <T,>(xs: T[], i: number, d: number) => { const j = i + d; if (j < 0 || j >= xs.length) return xs; const c = [...xs]; [c[i], c[j]] = [c[j], c[i]]; return c; };

/** Editor for one interview version: questions (add, remove, reorder), rubric, reviewer guidance, format and limits.
 * Rubric, reviewer guidance and example questions never reach candidates; the preview shows exactly what they see. */
export function InterviewBuilder({ v, onChange, competencies, disabled }: { v: VersionBody; onChange: (v: VersionBody) => void; competencies: string[]; disabled?: boolean }) {
  const set = (p: Partial<VersionBody>) => onChange({ ...v, ...p });
  const setQ = (i: number, p: Partial<LibQuestion>) => set({ questions: v.questions.map((q, j) => (j === i ? { ...q, ...p } : q)) });
  const setR = (i: number, p: Partial<RubricItem>) => set({ rubric: v.rubric.map((r, j) => (j === i ? { ...r, ...p } : r)) });
  return (
    <fieldset disabled={disabled} className="space-y-6" data-testid="interview-builder">
      <Field label="Candidate instructions" htmlFor="iv-instr"><Textarea id="iv-instr" rows={3} value={v.instructions} onChange={(e) => set({ instructions: e.target.value })} /></Field>

      <section className="space-y-3">
        <div className="flex items-center justify-between"><h3 className="font-semibold">Questions ({v.questions.length})</h3>
          <Button type="button" size="sm" variant="secondary" disabled={v.questions.length >= 20}
            onClick={() => set({ questions: [...v.questions, { id: nextId(v.questions), prompt: "", type: "open", required: true, competency: competencies[0] ?? null, max_minutes: 3, reviewer_guidance: "" }] })}>
            <Plus className="size-4" aria-hidden />Add question</Button></div>
        <AnimatePresence initial={false}>
          {v.questions.map((q, i) => (
            <motion.div key={q.id} layout initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, height: 0 }} transition={transitions.base}
              className="space-y-2 rounded-xl border border-border bg-surface p-3" data-testid="builder-question">
              <div className="flex items-start gap-2">
                <span className="tnum mt-2 w-6 text-sm font-semibold text-muted">{i + 1}.</span>
                <Textarea aria-label={`Question ${i + 1}`} rows={2} className="flex-1" value={q.prompt} onChange={(e) => setQ(i, { prompt: e.target.value })} />
                <div className="flex flex-col gap-1">
                  <Button type="button" size="sm" variant="ghost" aria-label={`Move question ${i + 1} up`} disabled={i === 0} onClick={() => set({ questions: move(v.questions, i, -1) })}><ArrowUp className="size-4" /></Button>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Move question ${i + 1} down`} disabled={i === v.questions.length - 1} onClick={() => set({ questions: move(v.questions, i, 1) })}><ArrowDown className="size-4" /></Button>
                  <Button type="button" size="sm" variant="ghost" aria-label={`Remove question ${i + 1}`} onClick={() => set({ questions: v.questions.filter((_, j) => j !== i) })}><Trash2 className="size-4" /></Button>
                </div>
              </div>
              <div className="grid gap-2 pl-8 sm:grid-cols-4">
                <Select aria-label="Question type" value={q.type} onChange={(e) => setQ(i, { type: e.target.value as LibQuestion["type"] })}>{QUESTION_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}</Select>
                <Select aria-label="Competency" value={q.competency ?? ""} onChange={(e) => setQ(i, { competency: e.target.value || null })}>
                  <option value="">No competency</option>{competencies.map((c) => <option key={c} value={c}>{c}</option>)}</Select>
                <label className="flex items-center gap-2 text-sm">Minutes <Input aria-label="Suggested minutes" type="number" min={1} max={30} className="w-20" value={q.max_minutes} onChange={(e) => setQ(i, { max_minutes: Number(e.target.value) || 1 })} /></label>
                <label className="flex items-center gap-2 text-sm"><input type="checkbox" checked={q.required} onChange={(e) => setQ(i, { required: e.target.checked })} />Required</label>
              </div>
              <div className="pl-8"><Input aria-label="Reviewer guidance (reviewers only)" placeholder="Reviewer guidance: what a strong answer covers (never shown to candidates)" value={q.reviewer_guidance} onChange={(e) => setQ(i, { reviewer_guidance: e.target.value })} /></div>
            </motion.div>
          ))}
        </AnimatePresence>
      </section>

      <section className="space-y-3">
        <div className="flex items-center justify-between"><h3 className="font-semibold">Rubric</h3>
          <Button type="button" size="sm" variant="secondary" onClick={() => set({ rubric: [...v.rubric, { criterion: "", competency: competencies[0] ?? null, description: "", weight: 1 }] })}><Plus className="size-4" aria-hidden />Add criterion</Button></div>
        {v.rubric.map((r, i) => (
          <div key={i} className="grid gap-2 rounded-lg border border-border p-2 sm:grid-cols-[1fr_180px_90px_auto]">
            <Input aria-label="Criterion" placeholder="Criterion" value={r.criterion} onChange={(e) => setR(i, { criterion: e.target.value })} />
            <Select aria-label="Criterion competency" value={r.competency ?? ""} onChange={(e) => setR(i, { competency: e.target.value || null })}><option value="">Any</option>{competencies.map((c) => <option key={c} value={c}>{c}</option>)}</Select>
            <Input aria-label="Weight" type="number" min={1} max={10} value={r.weight} onChange={(e) => setR(i, { weight: Number(e.target.value) || 1 })} />
            <Button type="button" size="sm" variant="ghost" aria-label="Remove criterion" onClick={() => set({ rubric: v.rubric.filter((_, j) => j !== i) })}><Trash2 className="size-4" /></Button>
            <Input aria-label="Criterion description" className="sm:col-span-4" placeholder="What reviewers look for" value={r.description} onChange={(e) => setR(i, { description: e.target.value })} />
          </div>
        ))}
        <Field label="Overall reviewer guidance" htmlFor="iv-guid" hint="Reviewers only."><Textarea id="iv-guid" rows={2} value={v.reviewer_guidance} onChange={(e) => set({ reviewer_guidance: e.target.value })} /></Field>
        <Field label="Approved follow-up questions" htmlFor="iv-ex" hint="Candidates may be asked these as adaptive follow-ups (and they set the difficulty for AI follow-ups). Press Enter after each.">
          <TagInput id="iv-ex" value={v.example_questions} onChange={(example_questions) => set({ example_questions })} placeholder="e.g. How would you test this?" />
        </Field>
      </section>

      <section className="space-y-3">
        <h3 className="font-semibold">Format and limits</h3>
        <fieldset className="space-y-2 text-sm">
          <legend className="sr-only">Interview format</legend>
          <label className="flex items-center gap-2"><input type="radio" name="iv-format" checked={v.format !== "live"} onChange={() => set({ format: "async" })} />Timed written or recorded answers</label>
          <label className="flex items-center gap-2"><input type="radio" name="iv-format" checked={v.format === "live"}
            onChange={() => set({ format: "live", answer_formats: v.answer_formats.includes("text") ? v.answer_formats : [...v.answer_formats, "text"], duration_minutes: v.duration_minutes ?? 15 })} />
            Live AI interview (experimental): a spoken conversation with an AI interviewer</label>
        </fieldset>
        {v.format === "live" && (
          <div className="space-y-3 rounded-lg border border-border p-3" data-testid="live-settings">
            <p className="text-xs text-muted">Candidates can always choose the written timed format instead (same questions and time). The interviewer asks the approved questions in order, may ask follow-ups within the competencies, and never gives hints, answers or criteria. Only the transcript is kept; a person decides.</p>
            <div className="grid gap-3 sm:grid-cols-4">
              <Field label="Questions to ask" htmlFor="iv-maxq" hint="Empty = all"><Input id="iv-maxq" type="number" min={1} max={20} value={v.max_questions ?? ""} onChange={(e) => set({ max_questions: e.target.value ? Number(e.target.value) : null })} /></Field>
            </div>
            <Field label="Interviewer instructions" htmlFor="iv-ivi" hint="Tone and focus for the AI interviewer, e.g. 'Ask for concrete examples'. Never mention protected characteristics.">
              <Textarea id="iv-ivi" rows={2} maxLength={2000} value={v.interviewer_instructions} onChange={(e) => set({ interviewer_instructions: e.target.value })} />
            </Field>
          </div>
        )}
        <div className="flex flex-wrap gap-4 text-sm">
          {(["text", "audio"] as const).map((f) => (
            <label key={f} className="flex items-center gap-2"><input type="checkbox" checked={v.answer_formats.includes(f)}
              onChange={(e) => set({ answer_formats: e.target.checked ? [...v.answer_formats, f] : v.answer_formats.filter((x) => x !== f) })} />{f === "text" ? "Written answers" : "Recorded audio answers"}</label>
          ))}
        </div>
        <div className="grid gap-3 sm:grid-cols-4">
          <Field label="Duration (minutes)" htmlFor="iv-dur" hint="Empty = untimed"><Input id="iv-dur" type="number" min={5} max={180} value={v.duration_minutes ?? ""} onChange={(e) => set({ duration_minutes: e.target.value ? Number(e.target.value) : null })} /></Field>
          <Field label="Attempts" htmlFor="iv-att"><Input id="iv-att" type="number" min={1} max={5} value={v.max_attempts} onChange={(e) => set({ max_attempts: Number(e.target.value) || 1 })} /></Field>
          <Field label="Pass valid for (days)" htmlFor="iv-val"><Input id="iv-val" type="number" min={7} max={1095} value={v.validity_days} onChange={(e) => set({ validity_days: Number(e.target.value) || 365 })} /></Field>
          <Field label="Invitation expires (days)" htmlFor="iv-exp"><Input id="iv-exp" type="number" min={1} max={60} value={v.invitation_expiry_days} onChange={(e) => set({ invitation_expiry_days: Number(e.target.value) || 7 })} /></Field>
        </div>
        <div className="flex flex-wrap items-center gap-4 text-sm">
          <label className="flex items-center gap-2"><input type="checkbox" checked={v.adaptive} onChange={(e) => set({ adaptive: e.target.checked, max_followups: e.target.checked ? Math.max(v.max_followups, 1) : 0 })} />Adaptive follow-ups (AI, limited to the competencies above)</label>
          {v.adaptive && <label className="flex items-center gap-2">Up to <Input aria-label="Maximum follow-ups" type="number" min={1} max={5} className="w-16" value={v.max_followups} onChange={(e) => set({ max_followups: Number(e.target.value) || 1 })} /> follow-ups</label>}
        </div>
      </section>
    </fieldset>
  );
}
