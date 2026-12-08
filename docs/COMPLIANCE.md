# Compliance and data-protection controls (as built)

This page lists the controls the code actually implements, what each AI capability is allowed to see, and what is still
open. It is an engineering record for a work-trial build on synthetic data. **It is not legal advice, the platform is not
legally certified, and it does not claim to be GDPR compliant.** A lawful basis, a records-of-processing entry, a DPIA and
processor agreements still have to be settled by Aptura's privacy and legal owners before real candidate data is used.

## Notices are information, not consent

- The privacy notice and the "How we use AI" notice are versioned (`backend/app/modules/compliance/notices.py`). An
  acknowledgement stores the notice kind, version and a SHA-256 of the exact text shown (`acknowledgements` table).
- Registration requires ticking "I have read the privacy notice and how AI is used". The UI and the notice both say this
  records that the person was informed and **is not consent**. No processing in the code relies on it as a lawful basis.
- Before starting an assessment, the expert acknowledges that assessment version's policy (permitted tools,
  confidentiality, adjustments). The acknowledgement is tied to the version and the policy text hash.
- Changing a notice's text means publishing a new version; earlier acknowledgements keep pointing at the text they saw.

## Human decisions

| Decision | Who decides | What AI may do |
|---|---|---|
| Accept or reject an application | Ops | Nothing; AI output is shown as a labelled suggestion |
| Written assessment answer | Ops reviewer (AI score is a suggestion; auto-pass only on objective questions) | Suggest a score and rubric evidence |
| Uploaded files and URL deliverables | Ops reviewer, always | Nothing; files are never sent to a model |
| Numeric answers | Scored deterministically against the ops-set key and tolerance, like multiple choice; a numeric-only assessment can be auto-decided when ops enable it, otherwise ops review the attempt | Nothing |
| Interview outcome | Ops reviewer, with a written reason | Suggest scores on four separate dimensions from **written** answers |
| Assignment and staffing | Ops (409 with `blocked_by` when rules fail) | Nothing |
| Work records and payouts | Two different ops users (four-eyes) | Nothing |

No voice, accent, tone, emotion or personality inference exists anywhere. Recorded interview audio is stored for a human
to listen to and is never sent to a model. The only "transcription" in the build is a placeholder labelled
**Simulated transcription**, and simulated transcripts are excluded from AI evaluation.

## What each AI capability receives

Each capability has its own model id setting (`*_MODEL`, default Claude Haiku 5.5), and every call is logged in `ai_calls`
with capability, provider, model, prompt version, tokens, cost (when the provider reports it), latency and outcome. Prompt
and response bodies are not logged.

| Capability | Sent to the model | Never sent |
|---|---|---|
| `cv_parser` | Text extracted from the CV the expert uploaded | ID documents, contact details beyond what is in the CV text, other experts' data |
| `grading` | Question, rubric, the expert's written answer | Uploaded files, URLs' contents, identity, notes |
| `assessment_generation` | Ops brief (role, skills, difficulty) | Any expert data |
| `assistant` | The question, plus a small snapshot from allowlisted read-only functions over **the signed-in expert's own** records (profile summary, applications, assessments, availability, projects, Project Hub text, support requests, earnings totals) | Contact details, ID documents, banking data, internal ops notes, AI analyses of the expert, answer keys, other experts' records |
| `interview_evaluation` | Interview questions and the expert's typed answers or live speech-to-text transcript | Audio, simulated transcripts, identity, notes |
| `integrity_followups` | Up to three question prompts and the expert's own written answers they relate to, plus signal labels | Identity, profile, files, links, reviewer notes, other experts' answers |
| `assistant_restricted` | The question, recent turns, the active work's candidate instructions and field names, guidance and permitted generic examples, policy text, and allowlisted admin snapshots of the expert's own records | Answer keys, rubrics, reviewer or interviewer guidance, other experts' data, draft answers |
| `assistant_guard` | The active work's candidate instructions and field names, the question, the draft reply | Everything else |
| `interview_followup` | The version's approved competencies, interviewer instructions and example questions, the questions asked so far and the expert's last six typed answers, remaining follow-ups and minutes | Audio, simulated transcripts, identity, scores, other sessions |
| `job_description_draft` | The ops-entered job facts (title, skills, requirements, pay fields) | Any expert data |
| `interview_draft` | The ops brief (role, competencies, level, format) | Any expert data |
| `compliance_assistant` | The ops question, platform policy texts, the selected item's policy configuration, backend findings, declaration status, rule-based signal summaries | Expert identity, answers, documents, banking data, reviewer notes and follow-up text |

Further rules enforced in code:

- The expert is always resolved from the session. No endpoint or model output can name another expert id; the
  assistant's request schema rejects unknown fields.
- The assistant has no database access of its own: it can only receive the output of the allowlisted functions. Links in
  its answers are stripped unless they point to an allowlisted in-app route or appear in a Project Hub resource it
  cited, it cites its sources, offers a person on
  every answer, is rate limited (30 questions per 10 minutes), does not store transcripts, and switches to a restricted
  mode (help topics only, no answers about content) while the expert has an assessment in progress.
- Model answers are validated against a strict schema; evidence quotes that do not appear in the source text are dropped.
- With `AI_PROVIDER=fixture` (the default) no external call is made and every AI-derived item is labelled as fixture
  output. An unparsed CV never gets a fabricated analysis.
- There is no silent fallback to another provider: a failed call is recorded as failed. OpenRouter calls set
  `allow_fallbacks: false` unless configured and `data_collection: deny` (hosts that retain or train on prompts are
  excluded; this is not a zero-retention guarantee).

## Shared compliance policy service

One backend module (`backend/app/modules/compliance/policy.py`) decides compliance for every workflow; both portals,
the assessment and proposal builders, submissions, onboarding, staffing and the assistants call it.

- **Hierarchy.** Platform-mandatory > project > assessment > proposal. Platform policies (independent work,
  confidentiality, sensitive-data check, human decisions) are code-defined and versioned. Project policies are versioned
  rows (`project_policies`); assessment policies live on immutable assessment versions; proposal-form policies on
  immutable form versions. A lower level can add rules and declarations; switching off a platform safeguard or a stricter
  parent rule is refused (`weakens_mandatory_policy`, `weakens_parent_policy`), and unknown rules are refused.
- **Checkpoints.** Assessment and proposal-form publication, assessment start (rules acknowledgement), submission
  (assessments and proposals), onboarding (accepting a project invitation) and staffing (assignment and extra-hours
  offers). A project policy change asks experts on the project to re-declare before more staffing.
- **Outcomes.** Allowed, warning, human review required (proceeds only with an audited reason, by an admin for
  assignment), blocked.
- **Structured errors.** Every finding has a stable `code`, `policy_id`, `policy_version`, `severity`, affected `field`,
  `explanation` and `resolution`, returned in `error.findings` and shown next to the field. A blocked submission keeps
  the expert's answers as a server-side draft.
- **Declarations.** Mandatory declarations (independent work and confidentiality at every submission; permitted tools
  when an assessment names them; "written without AI" when a project or form prohibits AI-written briefs; project and
  assessment extras) are stored in `submission_declarations` with the policy id, version and a hash of the exact text.
  They record what the person confirmed; they are not consent to processing.
- **Sensitive data.** Written answers are checked locally (no external call) for IBANs (mod-97), payment card numbers
  (Luhn), sort-code details and identity document numbers. A match blocks the submission; the value is never echoed.
- **AI assists only.** The ops compliance assistant explains policies and the backend's findings and may suggest clearer
  declaration wording; it cannot create, change or waive a policy, and its output is labelled as suggestions.

## Compliance workspace and project scope (PR #6)

Project policies are now built in a workspace with four tiers (details in [PROJECT_SCOPE.md](PROJECT_SCOPE.md)):

1. **Locked platform safeguards**, unchanged and still code-defined in `policy.py`.
2. **Approved templates** (`compliance/workspace.py`): versioned rule and declaration bundles. A compliance owner
   (`compliance.manage`) drafts them and someone else approves: the author can never approve their own template, and
   that holds for admins too. Approving retires older versions. Five defaults are installed on first use (concurrent
   first callers are safe: the insert is `ON CONFLICT DO NOTHING`).
3. **Project configuration**: project ops compose approved templates and extra declarations, choose the workflows the
   policy applies to (proposals, assessments, interviews, onboarding, staffing), preview the expert-facing text and the
   impact, and publish a new version. Composition (`policy.compose_templates`, the only place that checks templates
   for conflicting declaration wording) keeps the stricter rule and caps a version at
   `MAX_PROJECT_DECLARATIONS` (20) declarations, so every submission form can always take the complete set; the
   composed policy is still validated by `policy.py`, so it can't weaken a platform safeguard.
   - **Publish what was previewed.** The preview carries a `revision` token for the draft's content; publishing must
     send it back, and a draft saved by someone else in between is refused with `409 draft_changed`.
   - **No silent rebase.** A draft's base version is fixed when the draft starts. If any version is published
     meanwhile (including through the free-form editor), saving the draft again keeps the old base, the preview shows
     a `stale_draft` finding and publishing is refused; the owner discards the draft and starts again from the current
     policy.
   - **Retired templates.** A draft that uses a template retired since (for example by approving its newer version)
     still opens: the preview shows a blocking `template_not_available` finding and the builder lets the owner fix or
     discard it.
   - **Impact per workflow.** The preview compares old and new declarations per workflow, only where each version
     applies, and lists what is newly asked or no longer asked in each. Because declarations are matched by policy,
     version and id, members re-confirm onboarding declarations after every new version, even with unchanged wording.
   Earlier versions and their acknowledgements stay in history and are never silently invalidated.
4. **Custom requests** for anything templates don't cover, reviewed by a compliance owner who is not the requester. An
   approved request becomes a project-only template.

`current_project_policy(db, project_id, workflow)` returns a project's policy only for the workflows it applies to; the
workflow is required, so no enforcement path can apply a policy where it doesn't. `latest_project_policy` is for
version bookkeeping and display only. Declarations of a policy that covers **staffing** offers are confirmed with the
acceptance of the offer (the offer lists them; `project_declaration_missing` blocks an acceptance without them), and
team members can confirm them ahead of time on the project's declarations page. A refused acceptance records none of
them. Declarations of a policy that covers **interviews** are confirmed before the interview starts
(`policy.interview_start_check`, recorded against the session; the start and live-join requests carry them, and the
interview page lists them with checkboxes; rejoining an interview already in progress doesn't ask again). One interview can count for several projects, so the start and join requests accept up to `MAX_INTERVIEW_DECLARATIONS` (200) keys. The expert sees every declaration of the interview; ops see only those of projects in their view. Joining a project still asks only what onboarding covers. The project
policy editor, the save endpoint and the dry run accept up to `MAX_PROJECT_DECLARATIONS` declarations. A free-form save keeps the current version's workflows (unless the request names others) and its
template lineage.
Ops see and change only their own projects' policies; the free-form policy endpoint now needs `compliance.manage`.
The assistant recommends templates and drafts wording for the selected project only; it can't publish.

## Independent work and the assistant

The backend decides the assistant's mode from database state (`GET /me/assistant/mode`), so it holds on every page, in
every tab and in a new session. It is **restricted** while any assessment attempt or interview is in progress
(including a late one), and while the expert has a draft proposal whose effective policy (project policy plus form
policy) sets `ai_written_briefs_prohibited`. A draft proposal under a policy without that rule does not restrict the
assistant: with no other active work, the expert stays in normal mode. The panel then shows: "Independent-work mode is active.
I can explain instructions, provide permitted general examples and help you navigate the platform, but I cannot
complete your assessment, interview or proposal for you."

In restricted mode (ADR 0009):

1. **Rules first, no model.** Requests to write, improve, check or solve work, split requests across turns, pasted task
   text, continuations right after a refusal and requests for restricted information are refused by
   `compliance/policy.py` before any model call.
2. **Isolated context.** The model (`assistant_restricted`, prompt `assistant-restricted-v1`) gets the candidate
   instructions and field names of the active work, its guidance and permitted generic examples, the active policy and
   only the admin snapshot the question needs. Answer keys, rubrics, reviewer and interviewer guidance are loaded only
   to check the reply and never reach the model.
3. **Checks after the model.** A deterministic overlap check against hidden material and task text, then a separate
   guard model (`assistant_guard`, `assistant-guard-v1`) that sees only the work's instructions, the question and the
   draft reply. If the guard fails or is unsure, the reply is replaced with a safe explanation (fail closed).
4. **Stricter project policy wins.** A project policy can prohibit examples (they are removed from the context and the
   notice says so) and can prohibit the model altogether (answers then come from rules only).

Answers, refusals, handoffs and errors are labelled and styled differently, and every reply offers a person.

## Submission integrity

- **Signals, not verdicts.** After a submission the backend records review signals in `submission_signals`: identical
  files submitted by another candidate (SHA-256), heavily overlapping written answers or proposal briefs (5-word shingle
  Jaccard ≥ 0.6, explainable and local), a proposal that contradicts the confirmed profile, and optional detector
  results. Reviewers add notes and follow-up questions. Signals never change a score, status, ranking or matching rank;
  there is no aggregate "cheating score".
- **Expert's voice.** Ops share a signal with the expert, who can respond or challenge it under *Reviews of my work*.
  Only a person can record a **confirmed violation**, with a reason, and only after the expert has been shown the
  finding. Confirmed violations are separate from signals and surface at staffing as "human review required", never as
  an automatic block. The reason ops give when making an extra-hours offer covers the violations on record at that
  moment: if another is confirmed before the expert accepts, acceptance stops until ops review it and make a new offer.
  Every step is audited.
- **Drafts stay private.** Until an expert submits an attempt, its answers and uploads are their own draft: ops see the
  attempt's status but not its content (this includes input a policy check refused, such as banking details).
- **Follow-up questions.** Haiku may suggest neutral follow-up questions from the question prompts and the expert's own
  answers; suggestions that mention AI or copying are dropped, and ops edit them before anything is sent. Haiku is not
  used as an authorship classifier.
- **No intrusive monitoring.** No typing-speed, keystroke, clipboard, focus or browser monitoring exists.

### AI-content detector

`AIContentDetector` (`backend/app/modules/integrity/detector.py`) has a **disabled** provider (default: submissions are
shown as "not checked", never as passed or failed) and a **fixture** provider (`AI_CONTENT_DETECTOR=fixture`) whose
results are hash-derived, labelled simulated and for demos only. A detector score alone can't confirm a violation.

Before any real detector (for example Pangram) is enabled: a validated contract and DPIA entry; send answer text only;
run it in **shadow mode** for a defined period, where scores are stored for evaluation but not shown as signals; measure
false-positive rates on known human-written answers (including non-native English writers) and on known AI text;
agree a threshold and reviewer guidance; then enable it as a signal only, never as a penalty.

## External systems

No live third-party integration exists (no credentials, permissions or validated contracts).

- **Ashby (recruiting):** `RecruitingSyncProvider` boundary with a disabled provider; nothing claims to be synced.
- **Deel (onboarding, contracts, payments):** `OnboardingProvider` boundary with a disabled provider. The local
  identity review and typed-name MSA signature are trial stand-ins and are **not Deel**.
- **Task platform:** mock only, every value labelled simulated. Its time figures are not treated as verified hours:
  hourly records imported from it need ops to confirm the hours before approval.

## OpenRouter trial isolation

- The OpenRouter key lives only in the person's local `.env` (`OPENROUTER_API_KEY`), is read server-side, is never
  returned by any endpoint, logged or sent to the frontend, and is not in the repository.
- Live checks run against the synthetic CVs and synthetic answers in `backend/seed` and `backend/evals` only. The trial
  environment must not be pointed at a database with real candidate data; production would use Bedrock in the EU region.

## Files and uploads

- Type is checked against both the extension and the content (magic bytes for PDF, PNG, JPEG, Office files and ZIP;
  UTF-8 checks for text and code; WebM, WAV, MP3, M4A and Ogg headers for interview audio) with size caps; filenames are sanitised; assessment, Project Hub and interview-audio downloads use `Content-Disposition: attachment` (with an RFC 5987
  filename) and `nosniff`; CV previews for the owner and ops are served inline.
- Identity documents are downloadable by ops only and are reviewed by a person (no KYC provider).
- Work files uploaded for assessments are never sent to a model and are never auto-graded.

## Payments

- The platform records approved work and payout states (pending, approved, processing, paid) only. It **does not store
  bank details and does not execute payments**: marking a payout paid requires an external payment reference typed by ops.
- Rates are snapshotted on each work record from the accepted terms version in force that week, so later rate changes
  never rewrite history. Amounts in different currencies are never summed.
- How pay is calculated (hourly, per accepted task, fixed amount per week) is part of the engagement terms and is
  separate from how often it is paid (weekly, monthly with a cutoff, or on acceptance: each approved record is its own
  payment period).
- Data from the task platform comes from `MockTaskPlatformProvider`, is deterministic, is labelled **Simulated** in the
  UI and in each record's provenance, and is imported at most once per membership and week.

## Audit

State changes on applications, attempts, reviews, proposals, policies, declarations, integrity signals and decisions, memberships, availability reviews, staffing offers, invitations, work
records, payouts, feedback and interviews write an `audit_events` row with actor, from/to state, reason and metadata.
Each expert has a timeline built from these events.

## Data-subject requests and retention (manual for now)

- Requests for a copy, correction or deletion go through **Support** and are handled by a person; there is no automated
  export or erasure yet.
- The candidate-facing privacy notice (`2026-12-trial-3`) explains what is collected, why, how AI is used, when an assessment result is automatic and how to
  make a data request through Support, and says plainly that retention periods are not yet approved. Before real
  candidates: add the approved periods and a privacy contact to the notice (a new notice version).
- Proposed retention, to be confirmed by Aptura's legal owner and not yet automated: unsuccessful applications and their
  assessment records 12 months after the decision; identity documents deleted once verified plus 30 days; interview audio
  6 months after the decision; work records and payouts as long as tax and accounting law requires; audit events kept
  with the record they describe.

## Not done (known gaps)

- No automated retention jobs, subject-access export or erasure workflow.
- No DPIA, records of processing, processor agreements or international-transfer assessment (OpenRouter routes to US
  hosts); these are organisational tasks outside the code.
- No KYC provider or qualified e-signature; ID checks and MSA signing are manual/typed-name.
- No reasonable-adjustment workflow beyond Support requests and audited extra attempts.
- No live Ashby, Deel or AI-content-detector integration; similarity is word-overlap only (no semantic or cross-project
  corpus comparison).
