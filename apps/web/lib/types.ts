// Shapes returned by the API (mirrors backend Pydantic models; regenerate full types with `npm run gen:api`).
export type Me = { id: string; email: string; full_name: string; roles: string[]; expert_id: string | null; timezone?: string | null };

export type Step = {
  version_id: string; assessment_id: string; name: string; kind: string; version: number; question_count: number;
  time_limit_minutes: number | null; passing_score: number; max_attempts: number; carried_over: boolean;
};

export type Job = {
  id: string; job_type: "project" | "evergreen"; project_id: string | null; project_name: string | null;
  pool_id: string | null; pool_name: string | null; title: string; summary: string; description: string;
  requirements: string[]; skills: string[]; domain: string | null; pay_min: string | null; pay_max: string | null;
  pay_unit: string; currency: string; location: string; weekly_hours: string | null; status: string;
  visibility: "public" | "internal" | "invite_only";
  published_at: string | null; steps: Step[]; applicant_count: number | null;
  my_application: { id: string; status: string } | null;
  can_manage?: boolean; // public job page: staff may open this job in ops
  details?: JobDetails; interview_steps?: InterviewStep[];
};

export type JobDetails = {
  overview?: string; project_context?: string; responsibilities?: string[]; mandatory_qualifications?: string[];
  preferred_qualifications?: string[]; commitment?: string; compensation_note?: string; payment_schedule?: string;
  process?: string[]; ai_assisted?: boolean; human_reviewed?: boolean;
};

export type InterviewStep = {
  version_id: string; definition_id: string; name: string; version: number; question_count: number;
  duration_minutes: number | null; answer_formats: string[]; max_attempts: number; visibility: "catalogue" | "invitation";
  carried_over: boolean;
};

/** An interview requirement on an application or project membership (snapshot of the version required). */
export type InterviewRequirementOut = {
  requirement_id: string; version_id: string; definition_id: string; name: string; version: number; status: string;
  carried_over: boolean; added_by_transition?: boolean; duration_minutes: number | null; answer_formats: string[];
  attempts_used: number; max_attempts: number; passed_older_version: boolean;
  session: { id: string; status: string; outcome: string | null } | null;
};

export type AppStep = {
  requirement_id: string; version_id: string; name: string; kind: string; status: string; carried_over: boolean;
  attempts_used: number; max_attempts: number; time_limit_minutes: number | null; passing_score: number;
  latest_attempt: { id: string; status: string; attempt_no: number; final_score: number | null; auto_score?: number | null; grading_source?: string | null } | null;
};

export type Application = {
  id: string; job_id: string; job_title: string; job_type: string; status: string; submitted_at: string;
  decision_reason: string | null; steps: AppStep[];
};

export type Evidenced = { name: string; evidence: string | null; source?: string | null };

export type Profile = {
  id: string; email: string; full_name: string; phone: string | null; country: string | null; timezone: string | null;
  linkedin_url: string | null; headline: string | null; summary: string | null; years_experience: number | null;
  hourly_rate_expectation: string | null; weekly_availability_hours: number | null; skills: Evidenced[]; domains: Evidenced[];
  education: { degree: string; institution?: string | null; year?: string | null }[];
  employment: { title: string; organisation?: string | null; start?: string | null; end?: string | null; summary?: string | null }[];
  profile_version: number; profile_confirmed_at: string | null;
  cv: { id: string; filename: string; processing_status: string; processing_error: string | null; created_at: string } | null;
  extraction: { source: string; source_label: string; model_id: string | null; profile: any; analysis: any; created_at: string } | null;
};

export type Membership = {
  id: string; project_id: string; project_name: string; client_name: string | null; expert_id: string; expert_name: string;
  status: string; invited_at: string | null; assigned_at: string | null; ended_at: string | null; end_reason: string | null;
  terms: { version: number; role: string; rate: string; currency: string; rate_unit: string; weekly_hours: number | null; notes: string; accepted_at: string | null } | null;
  steps: { requirement_id: string; name: string; status: string; carried_over: boolean; score: number | null }[];
  interview_steps?: InterviewRequirementOut[];
  blockers: { code: string; message: string; overridable?: boolean }[];
  eligibility_override: { codes: string[]; messages: string[]; reason: string; by: string; at: string } | null;
  credit?: { channel: string; via: "application" | "project_invitation"; credited_to: string | null } | null;
};

export type Project = {
  id: string; name: string; client_name: string | null; description: string; status: string; capacity: number;
  assigned_count: number; mandatory_skills: string[]; preferred_skills: string[]; domains: string[];
  min_years_experience: number | null; default_rate: string | null; currency: string; weekly_hours: number | null;
  pay_basis?: "hour" | "task"; min_minutes_per_task?: number | null; max_minutes_per_task?: number | null;
  start_date: string | null; end_date: string | null; assessments: { version_id: string; name: string; version: number }[];
  memberships: Membership[];
};

export type Assessment = {
  id: string; name: string; description: string; kind: string; skill_tags: string[];
  versions?: { id: string; version: number; status: string }[];
  latest: { id: string; version: number; question_count: number; passing_score: number; max_attempts: number; validity_days: number; time_limit_minutes: number | null; auto_decide: boolean } | null;
};
