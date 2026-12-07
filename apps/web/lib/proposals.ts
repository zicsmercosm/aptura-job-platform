// Proposal form types (mirror backend/app/modules/proposals/schemas.py).
export type FieldType = "short_text" | "long_text" | "single_select" | "multi_select" | "numeric" | "url" | "file";
export type FileType = "pdf" | "docx" | "xlsx" | "pptx" | "csv" | "txt" | "md" | "png" | "jpg" | "zip";
export type Prefill = "full_name" | "headline" | "country" | "years_experience" | "linkedin_url" | "skills";
export type FormField = {
  id: string; type: FieldType; label: string; help?: string; required?: boolean; options?: { id: string; text: string }[];
  min?: number | null; max?: number | null; max_words?: number | null; prefill?: Prefill | null; allowed_types?: FileType[];
};
export type Guidance = {
  purpose?: string; deliverables?: string[]; submission_requirements?: string[]; examples?: { title: string; body: string }[];
  permitted_tools?: string; deadline?: string | null;
};
export type ProposalFile = { id: string; field_id: string; filename: string; size_bytes: number; download: string };
export type Section = { id: string; title: string; description?: string; fields: FormField[] };
export type Role = { id: string; label: string; required_assessment_version_ids?: string[]; eligible?: boolean; missing?: string[] };
export type Category = { id: string; label: string; quota?: number | null; full?: boolean; used?: number; remaining?: number | null };
export type Finding = { code: string; policy_id: string; policy_version: string; severity: string; field: string | null; explanation: string; resolution: string };
export type ProposalForm = {
  id: string; project_id: string; project_name: string; version: number; status: string; title: string; instructions: string;
  sections: Section[]; roles: Role[]; categories: Category[]; max_open_per_expert: number; published_at: string | null;
  policy?: { rules?: Record<string, boolean>; declarations?: { id: string; text: string }[] };
  policy_check?: { outcome: string; findings: Finding[] };
  guidance?: Guidance; deadline_passed?: boolean;
  permitted_tools?: { text: string | null; ai_writing_prohibited: boolean; assistant_examples_prohibited: boolean };
  open_proposals?: { used: number; limit: number }; my_proposal?: { id: string; status: string; progress?: { required_total: number; required_done: number } } | null;
};
export type Answer = string | string[] | number | null;
export type Proposal = {
  id: string; form_id: string; project_id: string; project_name: string; title: string; form_version: number; role: string;
  category: string | null; status: string; answers: Record<string, Answer>; prefilled: string[]; draft_saved_at: string | null;
  submitted_at: string | null; decided_at: string | null; decision_reason: string | null; expert_name?: string; expert_id?: string;
  role_label?: string | null; category_label?: string | null; files?: ProposalFile[];
  progress?: { required_total: number; required_done: number; fields_total: number; fields_done: number };
};
export const FIELD_TYPES: { value: FieldType; label: string }[] = [
  { value: "short_text", label: "Short text" }, { value: "long_text", label: "Long text" },
  { value: "single_select", label: "Single choice" }, { value: "multi_select", label: "Multiple choice" },
  { value: "numeric", label: "Number" }, { value: "url", label: "Link (URL)" }, { value: "file", label: "File upload" },
];
export const FILE_TYPES: FileType[] = ["pdf", "docx", "xlsx", "pptx", "csv", "txt", "md", "png", "jpg", "zip"];
export const PREFILLS: { value: Prefill; label: string; types: FieldType[] }[] = [
  { value: "full_name", label: "Full name", types: ["short_text"] },
  { value: "headline", label: "Headline", types: ["short_text", "long_text"] },
  { value: "country", label: "Country", types: ["short_text"] },
  { value: "years_experience", label: "Years of experience", types: ["numeric"] },
  { value: "linkedin_url", label: "LinkedIn URL", types: ["url"] },
  { value: "skills", label: "Skills", types: ["short_text", "long_text"] },
];
