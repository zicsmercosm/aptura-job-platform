// Interview library types (mirror backend/app/modules/interviews/library.py).
export type LibQuestion = {
  id: string; prompt: string; type: "open" | "scenario" | "technical" | "behavioural"; required: boolean; competency: string | null;
  max_minutes: number; reviewer_guidance: string;
};
export type RubricItem = { criterion: string; competency: string | null; description: string; weight: number };
export type VersionBody = {
  instructions: string; questions: LibQuestion[]; example_questions: string[]; rubric: RubricItem[]; reviewer_guidance: string;
  answer_formats: ("text" | "audio")[]; max_attempts: number; validity_days: number; duration_minutes: number | null;
  invitation_expiry_days: number; adaptive: boolean; max_followups: number; change_note: string;
  // Experimental live AI interview: spoken, real-time, with the written timed format as the accessible alternative.
  format: "async" | "live"; max_questions: number | null; interviewer_instructions: string;
};
export type InterviewVersion = VersionBody & {
  id: string; definition_id: string; version: number; status: "draft" | "published" | "retired"; published_at: string | null;
  publication_problems: string[];
  used_by?: { jobs: { id: string; name: string }[]; projects: { id: string; name: string }[]; sessions: number };
};
export type InterviewDefinition = {
  id: string; name: string; description: string; domain: string | null; competencies: string[]; visibility: "catalogue" | "invitation";
  latest_published_version_id: string | null; latest_published_version: number | null; has_draft: boolean;
  versions: InterviewVersion[];
};
export type LibraryRow = Omit<InterviewDefinition, "versions"> & {
  versions: { id: string; version: number; status: string }[]; latest: InterviewVersion | null;
};

export const QUESTION_TYPES: { value: LibQuestion["type"]; label: string }[] = [
  { value: "open", label: "Open" }, { value: "scenario", label: "Scenario" }, { value: "technical", label: "Technical" }, { value: "behavioural", label: "Behavioural" },
];

export const emptyVersion = (): VersionBody => ({
  instructions: "", questions: [], example_questions: [], rubric: [], reviewer_guidance: "", answer_formats: ["text"],
  max_attempts: 2, validity_days: 365, duration_minutes: 20, invitation_expiry_days: 7, adaptive: false, max_followups: 0, change_note: "",
  format: "async", max_questions: null, interviewer_instructions: "",
});

export function toVersionBody(v: InterviewVersion): VersionBody {
  const { instructions, questions, example_questions, rubric, reviewer_guidance, answer_formats, max_attempts, validity_days,
    duration_minutes, invitation_expiry_days, adaptive, max_followups, change_note } = v;
  const format = v.format ?? "async", max_questions = v.max_questions ?? null, interviewer_instructions = v.interviewer_instructions ?? "";
  return { instructions, questions: questions.map((q) => ({ ...q, required: q.required ?? true, competency: q.competency ?? null, max_minutes: q.max_minutes ?? 3, reviewer_guidance: q.reviewer_guidance ?? "", type: q.type ?? "open" })),
    example_questions, rubric: rubric.map((r) => ({ ...r, competency: r.competency ?? null, description: r.description ?? "", weight: r.weight ?? 1 })), reviewer_guidance,
    answer_formats, max_attempts, validity_days, duration_minutes, invitation_expiry_days, adaptive, max_followups, change_note,
    format, max_questions, interviewer_instructions };
}
