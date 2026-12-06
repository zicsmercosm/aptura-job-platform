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
| Numeric answers | Scored against the ops-set key and tolerance; ops review the attempt | Nothing |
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
| `interview_evaluation` | Interview questions and the expert's typed answers | Audio, simulated transcripts, identity, notes |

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
- Data from the task platform comes from `MockTaskPlatformProvider`, is deterministic, is labelled **Simulated** in the
  UI and in each record's provenance, and is imported at most once per membership and week.

## Audit

State changes on applications, attempts, reviews, memberships, availability reviews, staffing offers, invitations, work
records, payouts, feedback and interviews write an `audit_events` row with actor, from/to state, reason and metadata.
Each expert has a timeline built from these events.

## Data-subject requests and retention (manual for now)

- Requests for a copy, correction or deletion go through **Support** and are handled by a person; there is no automated
  export or erasure yet.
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
