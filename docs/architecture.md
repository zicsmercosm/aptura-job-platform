# Expert Sourcing & Workforce Management Platform

**Architecture and implementation plan**  
**Date:** 6 December 2026  
**Status:** Proposed target architecture; two-day work-trial scope explicitly separated from subsequent delivery.  
**Target:** AWS production deployment; reproducible local development and demo.

## 1. Product brief and boundaries

The platform takes an expert from discovering a job through application, assessment, onboarding, staffing and ongoing engagement. It gives the internal team a shared system for sourcing, vetting, contracting and managing experts, and enables re-sourcing from an existing qualified talent pool.

There are two logical interfaces on one backend: the external expert portal and the internal back-office. The back-office has operations, project management and platform administration workspaces. Experts can also receive project-scoped reviewer or team lead responsibilities without losing their expert workspace.

The original trial prioritises (1) a working end-to-end journey, (2) talent intelligence and (3) depth of assessments and operational features. Weekly capacity planning, payments, profile freshness, contextual support and role progression extend the product naturally, but must not displace the core journey. The actual task execution platform, including task-level work and reviews, is out of scope; performance data can later arrive from an external system.

### Design principles

- Expert-centric rather than application-centric: one account and durable profile, reusable credentials, many applications and project engagements.
- One source of truth: both portals read the same committed records. Explicit queries, notifications and polling communicate changes; no parallel database to synchronise.
- Modular monolith: clear business boundaries, one API, one relational database, independently scalable workers.
- Separate business lifecycles: applications, credentials, attempts, invitations, commitments and payments have independent states.
- Explicit, server-enforced permissions and transitions; blocked actions explain their prerequisites.
- AI extracts, grades and assists. Humans retain control over consequential decisions; evidence and uncertainty are visible.
- Privacy by design, accessible UI, reproducible local setup and production-compatible interfaces.

## 2. Technology decisions

| Layer | Choice | Rationale |
|---|---|---|
| Frontend | Next.js App Router, TypeScript | One application, shared components, distinct workspaces |
| UI | Tailwind CSS, shadcn/ui, CSS design tokens, next-themes | Accessible, responsive light/dark themes and rapid delivery |
| API client | Generated TypeScript client from OpenAPI, TanStack Query | Typed calls, caching, mutations, status polling and invalidation |
| API | Python 3.12, FastAPI, Pydantic | Typed REST, clear commands and AI ecosystem |
| Persistence | SQLAlchemy 2.x, Alembic, PostgreSQL 16 + pgvector | Transactions, constraints, full-text and semantic retrieval |
| Files | S3-compatible interface, MinIO locally | Private CVs, ID documents, contracts and interview media |
| Queue | SQS standard queue + DLQ, ElasticMQ locally | Asynchronous processing; at-least-once delivery |
| Durable events | PostgreSQL transactional outbox | Atomic state changes and reliable publication |
| LLM | Claude Haiku 5.5: OpenRouter for the live trial, Bedrock for AWS production, fixture offline | Structured extraction, rubric grading, support and interview questions |
| Embeddings | Titan Text Embeddings V2, 1024 dimensions, configured separately from the LLM | Professional-content semantic search without a separate vector DB |
| Speech | Browser MediaRecorder; Amazon Transcribe adapter | Recorded interview; later streaming transcription and turn-taking |
| Authentication | Local email/password sessions; Cognito target | No end-user AWS credentials; server-side RBAC and object checks |
| Scheduling | Worker clock locally; EventBridge Scheduler in AWS | Recurring availability, CV refresh and payout preparation |
| Tests | pytest, Playwright, small AI evaluation dataset | Rules, integration, two-role journey and AI quality |
| Local deployment | Docker Compose | One documented startup command and labelled fixtures |
| Production | ECS Fargate, RDS, S3, SQS, Bedrock | Container parity, managed infrastructure and independent scaling |

Model names are proposed configuration targets, not hardcoded dependencies. Verify exact model IDs, structured-output support, inference regions, account access, prices and latency before a live demonstration. No claim of benchmark superiority is made. Do not introduce GraphQL, Redis, Qdrant, GLiNER, LangChain, Kubernetes or a microservice mesh for this trial. REST and domain services are sufficient; additional transports may be added later.

## 3. System architecture

```mermaid
flowchart LR
    E[Expert workspace] --> WEB[Next.js shared app]
    O[Ops workspace] --> WEB
    PM[Project manager workspace] --> WEB
    R[Reviewer workspace] --> WEB
    A[Admin workspace] --> WEB
    WEB -->|REST / OpenAPI| API[FastAPI API and authorisation]
    API --> SVC[Domain services]
    SVC --> DB[(PostgreSQL + pgvector + outbox)]
    SVC --> OBJ[(Private object storage)]
    DB --> DISP[Outbox dispatcher]
    DISP --> Q[SQS-compatible queue + DLQ]
    Q --> W[Python worker]
    W --> DB
    W --> OBJ
    W --> AI[AI provider adapters]
    AI --> LLM[Bedrock LLM]
    AI --> EMB[Titan embeddings]
    AI --> STT[Transcribe]
    AI --> FIX[Local labelled fixtures]
    SCH[Recurring scheduler] --> Q
    W --> NOTIF[In-app / email notifications]
    API --> HELP[Contextual support service]
    HELP --> LLM
    HELP --> SVC
    W -.-> PAY[Future payout provider]
    EXT[External task platform] -.->|Future signed webhook / import| API
```

API and workers share domain code, schemas and transactions, not an HTTP round trip for every worker operation. An outbox dispatcher and worker may run in one local container but remain distinct processes or loops. The support chat can stream an answer through the API; long-running parsing, grading, media processing and payouts are asynchronous.

### Repository layout

```text
expert-sourcing/
├── apps/web/
│   ├── app/                # public jobs, auth, expert, ops, pm, reviewer, admin
│   ├── components/         # shared design system, layouts, support widget
│   ├── features/           # domain-specific UI
│   └── lib/                # API client, queries, auth, theme
├── backend/
│   ├── app/
│   │   ├── core/           # config, database, security, errors, clock
│   │   ├── modules/        # auth, experts, jobs, applications, assessments,
│   │   │                   # onboarding, contracts, pools, projects, staffing,
│   │   │                   # availability, intelligence, support, interviews,
│   │   │                   # notifications, audit, settings; later finance/time
│   │   ├── integrations/   # ai, storage, queue, identity, esign, speech, payouts
│   │   └── workers/        # handlers, outbox, scheduler
│   ├── migrations/
│   ├── seed/
│   └── tests/
├── evals/                  # synthetic CVs, interview rubrics, relevance cases
├── e2e/
├── infrastructure/         # AWS deployment mapping; CDK later if time allows
├── docs/architecture.md
├── docker-compose.yml
├── .env.example
└── README.md
```

Domain modules expose services and own their write invariants. Read-side reporting can use explicit cross-domain projections or joins rather than inefficient chains of service calls. Transactions are orchestrated by the application service for multi-module commands. Do not introduce an event bus or repository abstraction for every simple CRUD operation.

## 4. Identity, roles and project-scoped access

“Vets and contracts experts” in the original brief describes actions performed by ops, not mandatory separate roles. Ops retains the full original workflow. An account can have multiple roles; reviewer and team lead promotions are normally scoped to a project, not global administrator access.

| Role | Scope and responsibility |
|---|---|
| Expert (`expert`) | Own profile, applications, assessments, credentials, projects, commitments, support and earnings |
| Operations (`ops`) | Publish jobs, vet and contract experts, manage assessments, pools, projects and staffing; review operational exceptions |
| Platform Admin (`admin`) | Platform configuration, users, roles, automation, audit, security and authorised financial operations |
| Project Manager (`project_manager`) | Assigned projects only: requirements, staffing requests, capacity, team management, performance and timesheet decisions where delegated |
| Reviewer / Team Lead (`reviewer`, `team_lead`) | Explicitly assigned reviews or delegated team activities within the relevant project; retains expert access to own work |

PMs may search a limited projection of the qualified pool for their own project requirements, including people outside their current team. They do not gain general access to CV originals, identity documents, banking details, internal notes or unrelated projects. Ops handles any required contracts or vetting. Assignment and spending permissions can be delegated separately. Reviewers cannot approve their own assessments, timesheets or payouts. Public signup grants only the expert role. Role changes are audited; permission checks happen on every API request, not just in the UI. Revoked permissions take effect without waiting for a long-lived token to expire.

```mermaid
flowchart TD
    U[One account and login] --> EP[Expert workspace]
    U --> OP[Ops workspace if granted]
    U --> AD[Admin workspace if granted]
    U --> M[Project memberships / scoped grants]
    M --> PA[Project A: Expert]
    M --> PB[Project B: Reviewer]
    M --> PC[Project C: Manager / Team Lead]
```

Use platform role assignments (`user_roles`) and scoped project grants (`project_role_grants`, linked to a user and project, optionally to a membership). A staff PM need not have an expert profile. A promoted expert retains their identity, history, rate and commitments for unrelated projects. If a promotion changes the expert's paid responsibilities, issue a new effective-dated engagement terms version and require acceptance. Workspace switching changes navigation and context, not authorisation.

## 5. User experience and dashboard design

### Shared design system

- Light, dark and system theme options, accessible via the top bar or account menu. Persist the preference locally and optionally in the account settings. Prevent theme flash during initial rendering.
- Semantic colour tokens for background, surface, text, borders, charts, success, warning and danger. Test contrast in both themes; show status text/icons, not colour alone.
- Responsive, keyboard-accessible navigation, visible focus, labelled forms, meaningful empty/error/loading states and clear retry actions.
- Expert UI is friendly, action-oriented and mobile-ready. Back-office UI is denser, with searchable tables, filters, side panels and timelines. Use common components rather than duplicated styles.
- No dead buttons or placeholder screens presented as implemented features. Hide or explicitly label roadmap functionality.

### Workspaces

| Workspace | Home and primary navigation |
|---|---|
| Guest | Browse published jobs and pay, requirements, assessment steps, sign in/create profile |
| Expert | Required actions, urgent availability banner, active projects, applications, assessments, onboarding, profile, opportunities, support; later hours, earnings and payment setup |
| Ops | Pipeline and queues, jobs, applicants, assessment library, talent pool, contracts, projects, expert record, staffing gaps, notifications |
| PM | Assigned projects, demand vs committed capacity, current team and external pool matches, weekly allocations, invitations, delegated approvals |
| Reviewer/Lead | Assigned reviews, authorised team and project information; links back to personal expert workspace |
| Admin | Users/roles, settings, automation schedule, audit, processing health, authorised payment administration |

The expert home should show the next required application/onboarding action, a profile-refresh reminder when due, availability for the next operational week, existing commitments and project invitations. Financial cards must distinguish estimated, submitted, approved and paid earnings. When finance is not implemented, omit these cards or clearly label a non-interactive preview.

Use TanStack Query invalidation after mutations and short polling on cross-portal status views. The API remains authoritative. The back-office expert record contains original and confirmed profile, CV analysis, applications, attempts, reusable credentials, offers, project history, scoped notes and audited transitions.

## 6. Expert lifecycle and evergreen sourcing

An evergreen job is an ongoing recruitment entry point with no immediate project attached, for example “Full-stack Developer Talent Pool.” A successful applicant becomes a qualified, searchable expert. The expert may also qualify for AI engineering or other pools. A job is not the pool itself. Project-specific jobs target immediate project demand and can also contribute qualified talent to the central pool.

Talent pools are named collections with manual membership and/or saved filters. A person may belong to multiple pools without duplicate accounts. Pool qualification and staffing readiness are different: a vetted expert may still need identity verification or a current MSA. Project-specific jobs reference a project; evergreen jobs have no project reference and may reference a named pool. Rates for evergreen jobs are indicative ranges, not promises of work or guaranteed engagement rates.

```mermaid
flowchart LR
    G[Browse jobs] --> L[Sign in / register]
    L --> P[Reusable expert profile]
    P --> AP[Application]
    AP --> AS[Assessment requirements]
    AS --> V[Ops vetting decision]
    V --> Q[Qualified talent pool]
    V --> D[Project-specific opportunity]
    Q --> M[Match to project requirements]
    D --> I[Project invitation]
    M --> I
    I --> T[Accept engagement terms]
    T --> C[Verify reusable credentials / project tests]
    C --> S[Ops or authorised PM assigns]
    S --> W[Active project and weekly capacity]
    W --> M
```

### Contracts and offers

- Platform admission offer (where required by the onboarding workflow), verified identity and current MSA are reusable platform-level credentials. An evergreen offer may qualify the expert without guaranteeing an engagement.
- Project invitation/engagement carries client, role, rate, currency, commitment, duration, payout policy and versioned project-specific terms (e.g. NDA, IP or data handling). Different projects can have different clients and agreements.
- Store immutable accepted terms and signature evidence; a rate, contract or payout policy change creates a new effective-dated version. Do not overwrite accepted history.
- Before assignment, confirm active project, valid onboarding, accepted project terms, required project agreement/test, capacity and authorisation. Return `409` with `blocked_by` codes and human-readable explanations.
- Manual identity verification is explicitly labelled and uses synthetic documents during the trial. Ops approves/rejects with a reason; no biometric verification claim. E-signing for trial captures displayed agreement version/hash, explicit consent, typed name, timestamp and signature evidence; production legal review and provider integration remain separate work.

### Independent state machines

| Aggregate | Typical states / transitions |
|---|---|
| Job | draft → published → closed |
| Application | submitted → assessing → under_review → accepted/rejected; withdrawn and audited reopening supported |
| Assessment attempt | pending → in_progress → submitted → grading → auto_graded → passed/failed; retryable processing failure, expiry |
| Identity credential | pending → verified/rejected; resubmission; expiry/revocation |
| Platform MSA | required → signed → superseded/expired as policy requires |
| Platform offer | sent → accepted/declined/expired/withdrawn |
| Project membership | invited → accepted → requirements_pending → ready → assigned → completed/removed; declined/expired |
| Staffing request | draft → open → partially_filled → filled/closed/cancelled |
| Timesheet (later) | open → submitted → approved/returned; corrections via adjustment |
| Payout (later) | prepared → approved → processing → paid/failed/reversed |

Onboarding readiness is derived from valid credentials, not a single status that duplicates the application or offer. Application acceptance requires satisfaction of mandatory assessment rules or an explicit authorised, audited exception. Project removal preserves history and ends future recurring allocations, but does not erase earned payment obligations.

## 7. Data model

Use UUID primary keys, UTC timestamps, explicit foreign keys and unique constraints, immutable versions where evidence/terms matter, and migration-controlled schema. Durations use integer seconds or minutes; financial rates use fixed-precision decimals and amounts integer minor units with currency-specific rounding rules. Optional later tables are not a requirement to create unused schema during the trial.

```mermaid
erDiagram
    USERS ||--o| EXPERT_PROFILES : has
    USERS ||--o{ USER_ROLES : holds
    USERS ||--o{ PROJECT_ROLE_GRANTS : holds
    EXPERT_PROFILES ||--o{ EXPERT_DOCUMENTS : uploads
    EXPERT_PROFILES ||--o{ EXPERT_SKILLS : has
    EXPERT_PROFILES ||--o{ POOL_MEMBERSHIPS : joins
    TALENT_POOLS ||--o{ POOL_MEMBERSHIPS : contains
    CLIENTS ||--o{ PROJECTS : owns
    PROJECTS o|--o{ JOBS : links
    JOBS ||--o{ APPLICATIONS : receives
    EXPERT_PROFILES ||--o{ APPLICATIONS : submits
    APPLICATIONS ||--o{ APPLICATION_REQUIREMENTS : requires
    ASSESSMENT_VERSIONS ||--o{ ASSESSMENT_ATTEMPTS : defines
    EXPERT_PROFILES ||--o{ ASSESSMENT_ATTEMPTS : takes
    ASSESSMENT_ATTEMPTS o|--o{ APPLICATION_REQUIREMENTS : satisfies
    EXPERT_PROFILES ||--o{ IDENTITY_VERIFICATIONS : has
    EXPERT_PROFILES ||--o{ SIGNED_CONTRACTS : signs
    EXPERT_PROFILES ||--o{ PROJECT_MEMBERSHIPS : joins
    PROJECTS ||--o{ PROJECT_MEMBERSHIPS : staffs
    PROJECT_MEMBERSHIPS ||--o{ ENGAGEMENT_TERMS : versions
    PROJECT_MEMBERSHIPS ||--o{ MEMBERSHIP_REQUIREMENTS : requires
    PROJECT_MEMBERSHIPS ||--o{ WEEKLY_ALLOCATIONS : receives
    EXPERT_PROFILES ||--o{ WEEKLY_AVAILABILITY : declares
    PROJECTS ||--o{ STAFFING_REQUESTS : needs
    PROJECT_MEMBERSHIPS ||--o{ TIMESHEETS : reports
    TIMESHEETS ||--o{ EARNING_ENTRIES : accrues
```

### Core entities

| Table | Key fields / rules |
|---|---|
| `users`, `roles`, `permissions`, `role_permissions`, `user_roles` | Normalised unique email, password hash/session identity, multiple grants; seeded role policy |
| `project_role_grants` | user_id, project_id, role_id, optional membership_id, granted_by, revoked_at; audit every change |
| `expert_profiles` | user_id unique, personal details, headline, experience, timezone, preferred rate, confirmation time, profile_version, search_tsv |
| `expert_documents`, `cv_extractions` | expert_id, object key, document version/hash, extraction state; immutable parsed JSON, evidence, model/prompt/schema version, token usage |
| `skills`, `expert_skills`, `expert_domains` | Canonical aliases, professional domain, evidence/source, confirmed status; source document and version |
| `expert_embeddings` | expert_id, model_id, dimension, professional-content hash, profile_version, vector; separate embedding spaces |
| `talent_pools`, `pool_memberships` | name, criteria, expert_id, qualification status, source, added_by; unique pool/expert |
| `clients`, `projects` | client, description, requirements, required/preferred skills, capacity, dates, status, versioned embedding |
| `jobs` | type, nullable project_id/pool_id, title, JD, pay range/unit/currency, published_at, status; enforce valid type/link |
| `applications` | expert_id, job_id, profile_version/snapshot reference, status, reason; unique (expert_id, job_id) |
| `assessment_definitions`, `assessment_versions` | immutable published question/rubric snapshots, pass policy, max attempts, validity, time limit |
| `job_assessments`, `project_assessments` | Ordered requirements linked to immutable assessment versions |
| `assessment_attempts` | expert_id, version_id, attempt_no, context, answer/media refs, score breakdown, final outcome, review reason; unique expert/version/attempt_no |
| `application_requirements`, `membership_requirements` | Parent context, assessment version, satisfying_attempt_id, waiver evidence if allowed; check validity at decision time |
| `offers` | application_id, scope, immutable terms, expiry, acceptance/status |
| `identity_verifications` | expert_id, provider, restricted document ref, state, reviewed_by, reason, validity |
| `contract_templates`, `signed_contracts` | immutable template/version/hash; signer, explicit consent, evidence, signed document reference |
| `project_memberships` | project_id, expert_id, invitation and assignment status, dates, removal reason; partial unique active membership |
| `engagement_terms` | membership_id, version, role, rate, currency, hours, agreement versions, payout policy snapshot, effective dates, accepted_at |
| `project_agreements`, `signed_project_agreements` | project/version, document hash, membership and signature evidence; optional for projects without extra agreement |
| `expert_notes`, `integrity_signals` | restricted notes; duplicate document/email/phone signals for review, not automatic fraud verdicts |
| `notifications`, `audit_events` | recipient, action link, read_at; actor, entity, transition, reason, timestamp, minimal non-sensitive metadata |
| `outbox_events`, `processed_events` | unique event/idempotency keys, payload, attempts, dispatch and processing status |
| `platform_settings` | operational timezone, availability prompt policy, profile refresh interval, notification preferences; audit setting changes |

### Workforce and finance extensions

| Table | Key fields / rules |
|---|---|
| `weekly_availability` | expert_id, week_start, declared_minutes, baseline_commitment_minutes, confirmation_source, confirmed_at; unique expert/week |
| `project_commitments` | membership_id, recurring_minutes, effective date range, active status |
| `weekly_allocations` | membership_id, week_start, allocated_minutes, state; idempotent carry-forward |
| `staffing_requests`, `allocation_reservations` | project, week, skills, required minutes, budget, expiry, expert/reserved minutes |
| `profile_refresh_requests` | expert_id, profile_version, due_at, state, reminder count, confirmation date |
| `interview_sessions`, `interview_turns`, `interview_reports` | attempt, job/rubric version, questions, answer/transcript references, timestamps, separate score dimensions, review state |
| `support_conversations`, `support_messages` | user-owned context, safe metadata, messages, handoff; limited retention; optional persistence for trial |
| `time_entries`, `timesheets`, `timesheet_approvals` | engagement, work interval, weekly period, approved duration, reviewer, corrections |
| `payment_policies`, `earning_entries` | immutable terms/policy/rate references, work timestamp or segment, amount, currency, approval provenance |
| `payment_accounts`, `payout_batches`, `payouts`, `payout_items`, `payment_events` | provider tokens and masked account info, period, idempotency key, status, allocated ledger items, reconciliation |
| `performance_records` | expert/project, metric type, source, observed interval, rubric version, evidence, review status |

### Critical invariants

1. Every application/assessment/project transition and corresponding audit/notification/outbox record commits in one database transaction where applicable.
2. Attempt limits are enforced per expert and assessment version; lock a stable parent row (or dedicated attempt counter) before counting/inserting. Compatible valid passed attempts may satisfy several requirements without copying records. Never leak answer keys to candidates.
3. Assignment locks the project row before checking active capacity and unique membership; weekly allocation additionally locks a stable expert/week capacity row in consistent order. No overbooking from concurrent approvals.
4. Historical terms, signatures, assessment versions and earnings are never silently mutated. Expired/removed credentials do not automatically erase prior decisions or payments.
5. Queue duplicates do not duplicate domain effects. Document processing keys include document ID, pipeline version and processing generation; file hash is an integrity signal, not a cross-expert identity key.

## 8. Talent intelligence

### CV parsing and indexing

```mermaid
sequenceDiagram
    participant E as Expert
    participant API
    participant DB
    participant S as S3 / MinIO
    participant W as Worker
    participant AI as Bedrock
    E->>API: Authenticated CV upload
    API->>S: Private file and SHA256
    API->>DB: Document + outbox event
    API-->>E: Processing status
    W->>S: Fetch file
    W->>W: Extract PDF/DOCX text
    W->>AI: Structured CV extraction + analysis
    AI-->>W: Schema-constrained profile and evidence
    W->>DB: Immutable extraction and review draft
    E->>API: Review / correct / confirm
    API->>DB: Confirm profile version + indexing event
    W->>AI: Embed confirmed professional content
    W->>DB: Update index if profile version still current
```

Use PyMuPDF (subject to dependency licence review) or an appropriate PDF text extractor, python-docx for DOCX; optional OCR via Textract for scanned documents. Validate upload type, size (e.g. 10 MB), parsing limits and extracted content. One LLM call returns skills, domains, education, employment intervals, summary and evidence-backed analysis. Do not invent proficiency, years or missing information; calculate durations from dates where possible, avoiding double-counted overlapping roles. Normalise aliases using a skill catalogue. Store original extraction and human corrections separately. Do not treat employment gaps as evidence of dishonesty. Flag factual conflicts for review, and validate cited text against the document.

Only confirmed professional content is used for matching embeddings. An edit creates a new profile version and re-index event; stale worker results cannot overwrite newer versions. Names, contact details, protected characteristics, photographs, ID documents and unrelated personal content are excluded from matching inputs.

### Retrieval and explainable ranking

- SQL filters for qualification, project eligibility, mandatory skills, requested availability, applicable rate/budget and active engagement where relevant. Keep “qualified but not yet ready” visible separately from immediately staffable candidates.
- PostgreSQL full-text search + pgvector cosine similarity for semantic retrieval. Exact search is sufficient for 15 demo experts; use indexed candidate retrieval at production scale after measuring recall. Do not call an LLM for every candidate or search.
- Rank with configurable, versioned, deterministic features. Mandatory requirements are guards, not merely weighted points. Use structured evidence and optional bounded semantic relevance.
- *As built (Phase 2):* eligibility is `eligible`, `unknown` or `ineligible` and is re-evaluated at assignment; only an admin can override it, with an audited reason. Stale embeddings are excluded from similarity.

| Feature | Proposed weight |
|---|---:|
| Required/preferred skill relevance | 35% |
| Domain/semantic relevance | 25% |
| Relevant valid assessment scores | 20% |
| Relevant experience | 15% |
| Documented comparable past performance | 5% |

For known features, `fit = sum(weight × score) / sum(known weights)` and `coverage = sum(known weights) / sum(all weights)`. Show both; never display a high score with sparse evidence as equally well-supported as a high-coverage score. For the trial, sort by eligibility then fit with a coverage tie-breaker, expose a minimum-coverage filter and visibly label low-evidence results. A production calibration can tune rank policy against labelled relevance rather than treating missing data as failure. Removal from a project is not a performance score. Availability is a separate filter/sort or explicitly configured feature, never inferred from demographics. Score is a fit indicator, not a success probability.

Provide exact matched/missing skills, assessment version/score, experience evidence, availability source, score breakdown, coverage and readiness blockers. An optional LLM can summarise only supplied evidence; deterministic explanations remain authoritative. Persist match policy version and inputs on staffing decisions where necessary for audit. Pool search supports skills, domains, score, past projects, availability and qualification. Separate views for current team and new pool candidates.

### Evaluation

Use approximately 10 synthetic CVs across software, medicine, law, finance and mathematics with independently checked expected extraction. Measure precision/recall/F1, unsupported claim rate, schema validity, latency and actual token cost. Use a small set of labelled project-fit cases and verify deterministic score math, ranking and mandatory filters; expand to nDCG@k and calibration later. Never report fixture results as live model quality. Base-rate example only: 3,000 input + 1,500 output tokens at $0.10/$0.50 per million plus 1,500 embedding tokens at $0.02 per million would cost $0.00108/CV, excluding retries, regional premiums, OCR, storage and compute. Recheck actual rates and model access.

## 9. Assessment engine and AI interviewer

One versioned engine supports MCQ/multi-select, short/long written answers and recorded video interviews. Project-specific tests reuse it. Store attempts, time limits, server-enforced attempt limits, questions/rubrics, transcript revisions, scores and review decisions. Quizzes are deterministic. Written/video answers are graded against an explicit rubric by an AI provider, with quoted evidence and backend-computed totals. Ops reviews or overrides with a reason. A published assessment version and its answer keys are protected from candidate-facing endpoints.

### AI interview architecture

The interviewer uses the specific job description (JD), required competencies, assessment version, seniority and approved rubric to create relevant questions. It should support all expert domains, including AI training/evaluation and full-stack engineering. Do not generate arbitrary personal or protected-characteristic questions. Freeze an interview plan or approved question bank for comparability across candidates; adaptive follow-ups are bounded by the same competency/rubric and question/time budgets.

```mermaid
sequenceDiagram
    participant E as Expert
    participant UI as Interview UI
    participant API
    participant W as AI worker / interviewer
    participant STT as Speech transcription
    participant OP as Ops reviewer
    E->>UI: Consent, instructions, microphone test, start
    UI->>API: Create assessment attempt / session
    API->>W: JD + versioned competency rubric
    W-->>UI: Approved question / bounded follow-up
    loop Each turn
        E->>UI: Record answer
        UI->>API: Upload media / submit response
        API->>STT: Transcribe through authorised service
        STT-->>W: Transcript + quality metadata
        W-->>UI: Next question (adaptive mode only)
    end
    W->>W: Evidence-based rubric grading
    W->>API: Structured report + feedback + uncertainty
    API-->>E: Candidate-safe feedback / review status
    API-->>OP: Separate score dimensions and evidence
    OP->>API: Review / pass / decline / override with reason
```

**Trial depth:** recorded asynchronous interview with predefined or JD-generated questions, upload and transcription, grading and feedback is a stretch feature after the core quiz/written journey. If AWS speech access is unavailable, use clearly labelled transcript fixtures or text answers; do not pretend to have processed audio. **Target depth:** turn-based AI interviewer asks a question, receives a recording/transcript, optionally asks an evidence-seeking follow-up, and concludes with a summary. Streaming audio/STT and text-to-speech (e.g. Polly or approved speech provider) are later enhancements, not required to claim a functioning asynchronous assessment. Keep sessions resumable, time-limited, and handle microphone denial, network loss and transcription failure. Offer accessible written alternatives or accommodations where appropriate.

### Interview report: separate dimensions, no hidden composite

| Dimension | What to evaluate | Treatment |
|---|---|---|
| Technical/domain competence | Accuracy, depth, reasoning, domain examples, required skills | Primary job-specific rubric, evidence-backed |
| AI training/evaluation suitability | Ability to follow instructions, write rubrics, identify errors, justify evaluations, resolve ambiguities | Only for relevant JDs; preferably demonstrated with practical questions or project tests |
| Project fit | Required skills, relevant experience and assessed competencies vs JD | Separate matching feature; availability and terms are shown separately |
| Communication / explanation clarity | Whether the transcript communicates a coherent, understandable answer and explains reasoning | Separate optional rubric, not a default staffing penalty |
| Transcript observations | Filler-word counts, apparent repetitions, incomplete sentences, low-confidence segments, if actually present | Descriptive only; uncertain signals, not automatic negative scoring |
| Data quality | Transcription confidence if supplied, missing segments, audio/upload problems, language support | Review or retry when unreliable; do not penalise the candidate for technical failures |

The transcript may omit or normalise fillers, and a repetition may be an ASR error or a normal speaking pattern. Transcript alone cannot establish broken voice, pauses, stuttering, anxiety, confidence, deception, emotion or underlying ability. Do not infer disability, personality or protected characteristics, and do not score accent, speech disfluency, appearance or audio quality. When requested, present observed words or repetitions with evidence and uncertainty; candidate-facing feedback should be constructive (e.g. structure the answer, explain the rationale, give a concrete example), not a judgement about the person's voice. Score communication only when a demonstrably job-relevant competency is defined, with accessible alternatives and human review. By default technical/AI-training suitability and project fit drive ranking; communication and filler observations are not part of the general rank. Any approved job-specific communication weighting must be explicit, versioned, explained and reviewed for fairness.

The ops report should show independent cards for domain skills, AI training suitability (or N/A), project fit, communication clarity (or N/A), strengths, areas to improve, answer evidence, transcript quality and reviewer decision. Do not claim AI training ability merely from verbal fluency. Candidate feedback excludes internal notes, protected answer keys and confidential comparison data. Record model/prompt/rubric versions and review provenance; retain media only under an explicit retention policy and informed recording notice.

## 10. Context-aware AI support assistant

An expert should be able to ask for help from any authenticated page: “What do I need to finish?”, “Why is my application blocked?”, “How do I update my CV?” or “How many hours can I offer next week?” The assistant is a support and navigation layer, not an autonomous recruiter or payment authority.

### UI and context

A persistent chat launcher opens a side panel (mobile drawer) with page-aware suggested questions and action links. The client passes a canonical route key and permitted resource identifier, not the full DOM, raw page contents or arbitrary browser history. The backend verifies ownership and permissions and resolves a minimal live snapshot of relevant state. The assistant also uses versioned product help documents and workflow rules. Re-fetch context when navigating or asking a state-dependent question. Show sources such as “Your application status” or links to the relevant page; if data is unavailable, say so and offer human support.

```mermaid
flowchart LR
    UI[Expert chat panel] -->|Question + route key + resource ID| H[Support API]
    H --> AUTH[Session and object authorisation]
    AUTH --> CTX[Minimal trusted page context]
    CTX --> TOOLS[Read-only domain queries]
    CTX --> KB[Versioned help and FAQ content]
    TOOLS --> L[LLM with bounded context]
    KB --> L
    L --> V[Validated answer and allowlisted links]
    V --> UI
    V -.-> T[Escalate to support / ops]
```

| Page | Assistant can explain |
|---|---|
| Dashboard | Outstanding steps, weekly availability, existing commitments, profile refresh |
| Job detail / application | JD requirements, own status, deadlines, next step and authorised blockers |
| Profile | CV parsing status, corrections, skill updates and confirmation |
| Assessment | Instructions, time limit, attempt policy, accessibility and technical help; never provide answers or hints to active test questions |
| Onboarding | Identity verification status, MSA steps, offer acceptance; no raw identity documents in LLM prompts |
| Projects / availability | Own invitations, terms, workload, submission actions and next week |
| Earnings (when enabled) | Own approved vs pending earnings and payout status from ledger; no raw bank data or ability to initiate payouts |

Use a deterministic support context builder and route-specific FAQ retrieval before LLM generation. Read-only server queries enforce the same RBAC as normal pages. No unrestricted database access, external network tools, raw secrets, unrelated expert records, internal grading rubric keys or confidential ops notes. Treat page parameters, user messages and retrieved documents as untrusted; enforce allowlisted routes/actions and schema validation outside the model. During an assessment, restrict the assistant to logistics/navigation so it does not coach answers. The assistant must not accept contracts, change commitments, assign roles, pass assessments or initiate payments. Future write actions require explicit user confirmation and normal service checks. An escalation path creates a support request or directs to a documented contact; do not imply human support has been contacted unless recorded.

**Trial implementation:** read-only chat grounded in page-specific help plus own live status, with a small set of suggested prompts and fixture/FAQ fallback clearly labelled. Stream or return the response with timeouts and an error state. Do not build a general-purpose autonomous agent or a separate RAG stack. Retain conversation content only as needed, with redaction, rate limits, audit metadata and separate access controls. Use a compact evaluation set for blocked onboarding, unauthorised record requests, active-test answer requests and hallucinated payout claims.

## 11. Continuous talent freshness and weekly availability

### Profile refresh

Admin configures the profile refresh interval (default 90 days), reminder interval (proposed 7 days) and stale threshold (proposed 30 days after due date). Every eligible expert receives an in-app notification and, when email is configured, an email. The dashboard offers three actions: confirm unchanged profile, edit skills/experience, or upload a new CV. Confirmation resets the freshness clock; changes create a profile version and re-index professional data. Mark an overdue profile stale in ops views, not automatically ineligible. Deduplicate reminders per expert and due cycle.

### Operational calendar

The platform uses a single operational week: **Saturday 00:00 inclusive to the following Saturday 00:00 exclusive** (Friday end of day). Admin sets an IANA operational timezone; proposed trial default `Europe/London`. Store instants in UTC, derive week boundaries in the configured timezone and display the timezone clearly. Do not assume all weeks have exactly 168 elapsed hours around daylight saving changes. Do not retroactively change historical periods after a timezone policy change.

| Operational day | Action |
|---|---|
| Wednesday, 00:00 | Show next-week availability prompt on expert home (three calendar days before week closes) |
| Thursday | Reminder for unconfirmed experts |
| Friday | Red urgent banner with explicit “Confirm today” text and deadline |
| Saturday, 00:00 | Close prior week; roll forward valid recurring commitments; finalise unconfirmed availability as described below |

The dashboard banner shows the next week dates, current total commitment and a simple choice: **same**, **more** or **less** (including zero). More/less asks for hours or delta; an expert with no commitment can enter an initial total. Show resulting total, current/project-level commitments and potential extra hours. Confirmed state replaces the banner with a summary and allows edits until cutoff. Late changes trigger a PM review and cannot silently modify an existing allocation.

### Availability and commitment semantics

Availability is the expert's declared total capacity across all projects. A commitment is agreed work for a particular project, not a promise implied by available hours. Additional availability is not automatically allocated; reduced availability is a staffing exception to resolve, not cancellation of contracted work.

| Example: current recurring commitment 20 hours | Next-week availability | Action |
|---|---:|---|
| Same confirmed | 20h | Preserve valid recurring commitments |
| More confirmed | 30h | 10h spare capacity, available for suitable offers |
| Less confirmed | 15h | 5h shortfall, notify relevant PMs and resolve project allocations |
| Unavailable | 0h | Notify PMs; plan replacement or renegotiate commitments |
| No response | 20h assumed | Preserve existing valid commitments; no extra capacity assumed |
| New expert with no commitment and no response | Unknown | Not rankable as confirmed spare capacity; prompt for availability |

The baseline is the sum of commitments that are valid for the upcoming week, not last week's actual hours worked or a one-off allocation. Expired or completed engagements and one-off allocations do not renew. If existing recurring commitments end before the upcoming week, only remaining valid commitments carry forward. Record confirmation source (`confirmed_same`, `confirmed_increase`, `confirmed_decrease`, `carried_forward`, `unknown`) and timestamp, preserving history. An expert explicitly reporting less time can still have a higher outstanding commitment until the PM resolves it. For multiple projects, show the total shortage and relevant project commitments, without exposing unrelated project details to other PMs.

Use the following planning values:

```text
committed = sum(valid accepted allocations for next week)
reserved  = sum(unexpired additional staffing reservations)
spare     = max(0, confirmed_or_carried_capacity - committed - reserved)
shortfall = max(0, committed - confirmed_or_carried_capacity)
```

Unknown availability remains unknown; it is not equivalent to zero. Carried-forward availability supplies no speculative spare hours. Deduplicate by expert/week and membership/week. Use an injectable clock for testing Wednesday/Friday banners, Saturday rollover, timezone boundaries and scheduling without having to wait for the actual day.

### Project staffing and demand planning

A PM creates a staffing request with project, week, skill requirements, additional hours or target capacity, budget, urgency and optional role. Show required hours, already allocated hours, pending offers, confirmed spare capacity, shortages and remaining demand. Distinguish total target from incremental request to avoid double-counting.

The matching workspace offers two views: existing project members (for additional hours or delegated responsibilities) and qualified pool experts (for new engagements). Filters/sorts include skill fit, confirmed spare hours, assessment history, comparable past performance, rate, onboarding readiness and evidence coverage. Current team familiarity is a visible feature, not an automatic override of mandatory requirements.

PM can propose partial-hour allocations; reserve capacity while an offer is outstanding and release it on decline/expiry. The expert explicitly accepts extra commitments or a new engagement. Ops retains staffing oversight and handles contracts/vetting. If demand cannot be met from the pool, PM requests recruitment and ops publishes a new job. Concurrent allocation uses expert/week locking and validates contract/project limits; no silent overbooking. The platform suggests opportunities but never silently assigns work based on a weekly form.

## 12. Earnings, time tracking and payout design (extension)

The platform pays experts for approved work according to each accepted engagement's terms. Work reporting is always Saturday–Friday. Payment frequency can be **weekly (default)** or **monthly**, configurable at project level and snapshotted in accepted engagement terms. An expert can have multiple payment frequencies simultaneously.

### Payment policies and periods

| Policy | Behaviour |
|---|---|
| Weekly | Close work period at Saturday midnight; review timesheet; prepare approved payouts on the configured weekly initiation day (proposed Monday) |
| Monthly | Same weekly reporting and approval, accumulate approved earning entries for a defined calendar month; initiate on configured following-month day (proposed 5th) |
| Late approval | Carry outstanding eligible amounts to the next authorised payout, without losing the original work period |
| Changes to rate/frequency | New effective-dated terms and acceptance; preserve prior accruals and contractual obligations |

Monthly boundaries are distinct from week boundaries. Proposed accounting rule: allocate work by when it occurred in the operational timezone; split entries at calendar-month, operational-week and effective-rate boundaries before calculating accruals. A week spanning two months is not entirely assigned to whichever month it ends in. Document approval deadlines, holiday handling and late approval rules; payment initiation is not bank settlement. Avoid aggregating different currencies into an unlabelled total.

### Financial lifecycle

```mermaid
flowchart LR
    T[Timer / manual time entry] --> TS[Weekly timesheet]
    TS --> AP[Authorised PM or ops approval]
    AP --> L[Immutable earnings ledger]
    L --> B[Eligible weekly / monthly payout batch]
    B --> F[Authorised finance approval]
    F --> P[Payment provider]
    P --> R[Verified event / reconciliation]
    R --> H[Expert payment history]
```

Approved earnings reference the applicable engagement rate, duration, currency, terms version, work period and approval. Round according to documented currency/contract rules. Use idempotent payout items tied to ledger entries (one payable allocation per entry or tracked partial amount), transactional claims and unique provider/event references. On ambiguous provider responses, reconcile before retrying; never blindly send funds twice. Corrections use audited adjustment/reversal records. Separate timesheet approval from payout authorisation, prohibit self-approval and restrict financial access.

Expert earnings views: current week estimated/submitted/approved, pending payment, paid history, project rates, payout schedule and masked payment method. Payment setup should use a suitable provider's hosted/tokenised onboarding; store only necessary references and masked details, never raw account secrets. Payment providers, contractor/tax compliance, jurisdiction support and funding/reconciliation are future production work. Any trial ledger or payout simulation must be labelled, cannot move money and uses synthetic account references only.

### Time tracker

Phase 1: an authenticated web timer and manual timesheet. Select an active engagement, start/pause/stop, record server-side session timestamps and heartbeats, recover interrupted sessions, prevent concurrent timers, allow correction with reason, submit for approval. Use server-side validation, offline reconciliation where supported and explicit session boundaries. Do not confuse a timer with proof of productive work.

Phase 2: optional downloadable browser extension (Chrome/Edge) or Tauri desktop tracker. A normal web page cannot inspect arbitrary tabs or OS activity; an extension needs appropriate browser permissions, and desktop/browser integration is distinct. Track only during an explicitly started work session, only approved work-related domains/application categories, and show the expert exactly what is recorded. Prefer aggregated durations over raw URLs. Exclude private browsing, personal content, screenshots, passwords, keystrokes, messages and page contents. Provide pause/stop, notice, access, correction/dispute and retention controls. Never reduce pay automatically based solely on tab focus or idle signals. Monitoring requires a proportionate purpose, applicable legal/privacy review and worker transparency before deployment. No extension or desktop binary is promised for the core trial.

### Performance and promotions

The task execution system is outside scope. Store authorised manual feedback or import verified external metrics (quality, accepted work, approved hours, project outcomes) through a versioned API/webhook with source, interval, rubric and deduplication. Distinguish missing data from zero and compare only appropriate, comparable measures. Do not infer performance from project removal or browsing behaviour. Show expert-owned trends and scoped manager reports. A human can promote an expert to reviewer/lead on a specific project based on documented evidence; audit grant/revocation and update engagement terms if responsibilities/pay change. Do not implement actual work submission or task review screens in this platform.

## 13. APIs, background execution and local demo

### Representative REST commands

| Domain | Routes (illustrative) |
|---|---|
| Public/auth | `GET /api/v1/jobs`, `POST /auth/register`, `POST /auth/login`, `GET /me` |
| Profile | `POST /me/documents`, `GET /me/profile`, `POST /me/profile/confirm` |
| Applications | `POST /jobs/{id}/apply`, `GET /me/applications`, `POST /ops/applications/{id}/decision` |
| Job management | `POST /ops/jobs`, `POST /ops/jobs/{id}/publish` |
| Assessments | `POST /assessment-requirements/{id}/start`, `POST /attempts/{id}/submit`, `POST /ops/attempts/{id}/review` |
| Interview | `POST /attempts/{id}/interview`, `POST /interviews/{id}/turns`, `GET /interviews/{id}/report` |
| Onboarding | `POST /ops/offers`, `POST /me/offers/{id}/accept`, `POST /me/identity`, `POST /ops/identity/{id}/review`, `POST /me/contracts/{id}/sign` |
| Projects | `POST /ops/projects`, `GET /projects/{id}/matches`, `POST /projects/{id}/invitations`, `POST /me/invitations/{id}/accept`, `POST /memberships/{id}/assign` |
| Pool / availability | `GET /ops/talent`, `GET /me/availability/next`, `PUT /me/availability/{week_start}`, `POST /projects/{id}/staffing-requests` |
| Support/settings | `POST /support/messages`, `GET /me/notifications`, `PATCH /admin/settings` |
| Finance (later) | `POST /me/time-entries`, `POST /timesheets/{id}/submit`, `POST /timesheets/{id}/approve`, `GET /me/earnings` |

Paths are proposed contracts, not implemented endpoints. All protected endpoints derive actor from session, validate input, check ownership/role scope and return consistent typed errors. Pagination/filtering on list endpoints. `409` on invalid transitions/duplicates and structured readiness blockers; `202` for asynchronous requests with status resource. Apply idempotency keys or natural unique constraints on commands subject to retry. Generate the TypeScript client from the implemented OpenAPI schema; do not let agents independently invent contracts.

### Worker reliability

Write the domain change and outbox event atomically. Dispatcher claims pending events with bounded retries and sends to SQS; duplicate publication is possible, so the consumer deduplicates effects using event/domain identifiers and transactions. Acknowledge queue messages only after effects commit. Configure visibility timeout/extension for long jobs, retry backoff and DLQ. A failed parse/grade remains visible and retryable; never lose the application. Separate processing failure from business rejection. On explicit retry, create a new processing generation while preserving the original failure. Use version checks for stale results and reconcile orphaned uploads. Set bounded network timeouts, rate limits and model token budgets.

Recurring jobs: profile refresh daily; availability prompts Wednesday, reminders Thursday/Friday; Saturday period rollover and timesheet close; configurable payout preparation; credential expiry and reservation expiry checks. Local scheduler runs the same idempotent domain commands as AWS EventBridge-triggered jobs. Scheduler deduplication keys include policy, entity and period. Friday banner urgency is derived from server time and confirmation state, not reliant on a notification being delivered.

### AI provider abstraction and credentials

> **As built (Phase 2):** the LLM and embedding providers are separate interfaces with separate configuration
> (`LLM_PROVIDER`, `EMBEDDING_PROVIDER`: `fixture`, `openrouter`, `bedrock`); OpenRouter is the live trial provider.
> Vectors are stored per embedding space and never compared across spaces. See
> [ADR 0002](adr/0002-ai-providers-and-embedding-spaces.md) and `.env.example`; the block below is the original proposal.

```text
AIProvider: extract_cv(text, schema), grade_answer(answer, rubric),
            embed(professional_content), generate_interview_plan(jd, rubric),
            evaluate_interview(transcript, rubric), answer_support(context, question)
SpeechProvider: transcribe(media_ref)
StorageProvider: put, get, sign_download
QueueProvider: publish, receive, acknowledge
IdentityProvider / ESignProvider / PayoutProvider: separate domain-specific adapters
```

```dotenv
# Local no-cloud default (.env.example)
AI_PROVIDER=fixture
OPERATIONAL_TIMEZONE=Europe/London
PROFILE_REFRESH_DAYS=90
AVAILABILITY_PROMPT_DAYS=3
# Live server-side mode (configure locally or via AWS task role)
# AI_PROVIDER=bedrock
AWS_REGION=eu-west-2
CV_PARSER_MODEL=eu.anthropic.claude-haiku-5-5
GRADING_MODEL=eu.anthropic.claude-haiku-5-5
SUPPORT_MODEL=eu.anthropic.claude-haiku-5-5
INTERVIEW_MODEL=eu.anthropic.claude-haiku-5-5
EMBEDDING_MODEL=amazon.titan-embed-text-v2:0
EMBEDDING_DIMENSIONS=1024
AI_TIMEOUT_SECONDS=60
AI_MAX_RETRIES=3
```

These inference IDs must be confirmed in the actual AWS account; do not assume regional capability. An EU geographic inference profile may include London and is not necessarily EU-member-state-only. Verify data residency and fallback routing with the client. Never silently route personal data to a different region/provider.

Neither expert, ops nor admin application users need AWS credentials. Only the developer running live local mode or the production service task role authorises AWS calls. No permanent keys in the frontend, repository or demo account. Fixture mode exists so a reviewer can run the application locally without a cloud account. It must be labelled in the UI and logs: known synthetic CVs receive checked fixture extraction; unknown CVs receive text extraction/manual profile completion, not fabricated AI analysis. Written/interview fixture grading is limited to known cases or manual review; quiz grading is real deterministic code in either mode. FAQ-based support can function without a model. Fixture embeddings use a separate model namespace or deterministic lexical search; do not mix with Titan vectors. A real provider failure is shown as a failure, not silently replaced with synthetic success.

## 14. AWS deployment mapping

```mermaid
flowchart TB
    USERS[Expert and staff browsers] --> EDGE[CloudFront + WAF / HTTPS]
    EDGE --> ALB[Application Load Balancer]
    ALB --> WEB[ECS Fargate - Next.js]
    WEB --> API[ECS Fargate - FastAPI private service]
    API --> DB[(RDS PostgreSQL + pgvector Multi-AZ)]
    API --> S3[(Private S3 buckets / KMS)]
    DB --> D[ECS outbox dispatcher]
    D --> Q[SQS + DLQ]
    EV[EventBridge Scheduler] --> Q
    Q --> WK[ECS Fargate worker]
    WK --> DB
    WK --> S3
    WK --> BR[Amazon Bedrock]
    API --> BR
    WK --> STT[Amazon Transcribe]
    WK --> SES[Amazon SES]
    API --> AUTH[Cognito / staff SSO target]
    API -.-> OBS[CloudWatch / Secrets Manager / IAM]
    WK -.-> OBS
```

| Local | AWS target |
|---|---|
| `web`, `api`, `worker` containers | ECS Fargate services, ECR images, health checks, autoscaling |
| PostgreSQL + pgvector | RDS private subnets, backups, Multi-AZ, migration job |
| MinIO | S3 private objects, SSE-KMS, lifecycle policies, separate ID access |
| ElasticMQ | SQS standard queues, DLQ, visibility timeout |
| Local periodic scheduler | EventBridge Scheduler, timezone-aware schedule or periodic UTC checks |
| Local env / AWS developer credentials | Secrets Manager / SSM and least-privilege IAM task roles |
| Local password/session auth | Cognito with appropriate staff/expert identity configuration, MFA/SSO and stable internal identity mapping |
| AI fixture / live adapter | Bedrock via task role, approved regions and model policies |
| Container logs | CloudWatch structured logs, metrics, alarms and traces as needed |
| Local notifications | In-app + SES when configured |

VPC with private application/database subnets, restricted security groups, managed egress or appropriate VPC endpoints, TLS, least privilege and environment isolation. Route public traffic to web/API only as intended; keep direct origin access restricted. Use same-origin session handling for the app; disable shared caching for authenticated responses. Run Alembic migration as a controlled one-off deployment step, not independently from every replica. Monitor queue age, DLQ depth, AI latency/error/token cost, failed verification, staffing conflicts and scheduler lag. CI builds/tests images, publishes to ECR and deploys through reviewed IaC (CDK or equivalent). The trial is not a deployed or audited AWS system: Cognito migration, networking, IAM, deployment testing, backup recovery and production compliance require further work.

## 15. Security, privacy and AI governance

- Argon2id or suitable password hashing; HttpOnly, Secure (production), SameSite session cookies; CSRF protection on mutations, session expiry/revocation, rate limiting and staff MFA in production. Never trust role claims or route context alone.
- Object-level checks on every application, attempt, document, project, chat and financial query. Enforce least privilege for staff, PM and reviewers; log privileged changes. Keep internal notes and assessment answer keys outside expert APIs and AI support context.
- Private documents, short-lived authorised signed URLs, strict MIME/size checks, parser resource limits, malware scanning before production and separate access/retention for ID and interview media. Use synthetic data for trial; no real passport or banking details.
- Treat CVs, answers, transcripts, support prompts and retrieved content as untrusted. No arbitrary tool calls, prompt-supplied SQL or instructions taken from applicant documents. Validate schemas and evidence; guard against cross-user retrieval, prompt injection, excessive output and unsafe links.
- AI recommendations are reviewable and explainable. No decisions from protected characteristics, accent/disfluency, inferred emotion or unverified integrity flags. Support candidate correction and human review. Assess fairness and job relevance before deployment.
- Duplicate email/phone/CV/ID hashes are review signals; hash equality is not proof of identity or fraud. Avoid provider-specific email alias normalisation as a global identity rule. Document purposes, consent/notice where applicable, retention, access/deletion workflows and legal review before production.
- Audit events are append-oriented and minimise sensitive payloads. No raw CVs, identity data, transcripts, payment tokens or secrets in general logs. Encrypt transport/storage and isolate development/test from production.

## 16. Two-day build scope and sequencing

The complete document describes the target architecture, not a promise to build all modules in 48 hours. Build a vertical slice before parallelising. Keep a running end-to-end path; each optional feature must be genuinely usable if shown. A small, well-tested product is better than many dead screens.

| Priority | Deliverables |
|---|---|
| P0 — required | Reproducible Docker Compose, auth/RBAC foundation and two functional portals with light/dark mode; public job browsing, evergreen/project-linked job creation, CV upload/confirm, applications, reusable assessment engine with quiz and preferably written grading, ops review, offers, manual identity and MSA, project invitations/terms/assignment, central talent pool search and evidence-based ranking, returning application with compatible passed steps, expert history/basic notes/removal, seed data, README and full-journey tests |
| P1 — differentiators after P0 | Weekly availability prompt with carry-forward, project manager capacity/staffing view, scoped reviewer/lead grants/workspace switch, configurable 90-day profile refresh, in-app notification delivery, page-aware read-only AI support, project-level tests and attempt/validity policies beyond minimum, extraction eval, optional recorded interview with real transcript and separate report dimensions |
| P2 — stretch / roadmap | Full adaptive interviewer, time tracking, timesheet approval, earnings ledger, weekly/monthly payout configuration and dashboard, simulated payouts, richer analytics, support escalation workflow, enhanced fraud review |
| Future production | Real KYC/e-sign/payout providers, browser extension/desktop tracker, streaming voice interviews, external performance ingestion, SSO/MFA, retention/compliance operations, deployed IaC and load testing |

The P0 assessment path needs at least one working assessment; version IDs, valid credential reuse and server-enforced attempt/assignment rules are foundational even if full administrative editing is deferred. Keep basic expert history/removal if possible because they are explicitly in the brief. Do not build CDK, real payment flows or a tracker binary at the expense of the full journey. Cut adaptive/video interviews first if needed, then optional support and workforce extensions; retain the architecture note, tests and basic design quality. All unshipped routes must be hidden or clearly marked as roadmap, not passed off as working.

### Proposed work order

1. Freeze physical schema, transition rules, permission scopes, API contracts and repository conventions; start local infrastructure and seed.
2. Implement job/application/profile CV path with both portals. Prove authenticated upload, parsing, expert confirmation and ops applicant review.
3. Implement assessment, approval, offer, manual onboarding, MSA, project invitation and assignment. Run the two-role journey before further scope.
4. Add matching, pool search, evidence reasons and assessment reuse; polish core screens and themes, fix errors.
5. Add weekly capacity/PM features, contextual support or recorded interview as time permits; use the same domains and tests.
6. Run clean-start setup, final tests, live AI smoke test if credentials available, handover README, demo script and honest list of limitations.

If multiple coding agents are used, assign independent worktrees by domain/frontend/AI. One owner controls schema migrations, shared API contract and cross-domain transaction invariants. Merge small changes and test each integration. Follow the trial's AI-use rules and be able to explain all delivered code.

## 17. Test and evaluation plan

| Test | Acceptance condition |
|---|---|
| Clean startup | A new checkout starts with documented commands, migrations and repeatable seed; no AWS key required for fixture mode |
| Authentication/authorisation | Expert cannot access ops APIs or another expert's records; PM only sees authorised projects/pool projection; reviewer self-review denied |
| Multi-role | Project B promotion does not grant access to A/C; revocation takes effect and expert workspace remains intact |
| Job/apply | Only published jobs visible; duplicate application prevented; CV can be reused and corrected |
| CV/queue | Invalid file rejected; AI failure visible/retryable; duplicate event harmless; stale embedding cannot overwrite new profile; unknown fixture CV not fabricated |
| Assessment | Correct quiz score, no answer-key leakage, attempt limit race blocked, reused valid result, changed/expired version not reused, authorised override audit |
| Onboarding | Manual identity labelled, versioned MSA accepted, rejection/resubmit works; stale credential blocks new assignment |
| Staffing | Accepted terms required; mandatory skills/tests and capacity checked; concurrent assignment cannot exceed capacity; removal preserves history |
| Matching | Reproducible score and evidence, correct required/preferred skills, missing information shown, no sensitive feature or speech metric in general ranking |
| Weekly calendar (if shipped) | Wednesday prompt, Friday urgent, Saturday rollover, no response carry-forward, completed project excluded, unknown new expert, DST boundaries |
| Allocation (if shipped) | Reduced availability flags shortage, extra hours not assigned without consent, concurrent reservations cannot overbook |
| Support (if shipped) | Correct live blockers, own-record context only, safe route links, no active assessment answers, graceful AI failure |
| Interview (if shipped) | JD/rubric version frozen, valid transcript/quality handling, independent skill and communication reporting, no filler-based penalty, candidate-safe feedback |
| Payments (if shipped) | Correct rate snapshot/currency, split week/month boundaries, approved vs pending, no duplicate payout, simulated mode labelled |
| Themes | Light/dark/system, keyboard navigation, responsive and readable forms/status/charts |
| Playwright | One full journey across separate expert and ops browser contexts; verify state visible on both sides |

Use approximately 15 synthetic experts across domains, a few evergreen/project jobs, assessment fixtures, sample PDF/DOCX CVs, two clients/projects and different onboarding states. Seed representative roles and a multi-role expert if feature exists. Add focused unit tests for rules and integration tests against actual PostgreSQL for constraints/locking. AI evals are sanity checks, not claims of population-level validity.

## 18. README and live demo handover

Expected local startup (document actual prerequisites, ports, versions and commands when implemented):

```bash
cp .env.example .env
docker compose up --build
```

Use an explicit migration/seed command or a one-off init service; make seeding safe to repeat. Provide actual demo credentials, sample CV paths, fixture limitations, live provider configuration, tests and a reset command. Confirm that Docker startup does not require undocumented AWS credentials. No production secrets or personal data in repo.

Demo with two independent browser sessions:

1. Ops publishes an evergreen full-stack/AI expert job with an assessment and indicative pay.
2. Guest discovers it, registers, uploads a synthetic CV, reviews the parsed profile and applies.
3. Expert completes the assessment; ops views scores/evidence and passes the expert.
4. Ops sends offer; expert accepts, submits synthetic ID, ops verifies and expert signs current MSA.
5. Ops creates a client project, ranks the pool, invites the expert with project-specific terms; expert accepts and ops assigns. Expert sees active project.
6. Publish a second job and show one-click reapplication and reusable qualifications.
7. If implemented: show urgent availability prompt via controlled demo clock, more/less/no-response behaviour, PM staffing request and expert workspace promotion. Demonstrate page-aware support and/or a JD-based interview with independent report dimensions. Show light/dark mode.

Hand over repo, README, this architecture note, test results, known limitations and a short explanation of what was cut. For the live AI path, demonstrate a genuine configured provider only if access and smoke tests succeed; otherwise clearly show fixture mode and explain the adapter.

## 19. Decisions to confirm and next steps

- Single sourcing organisation assumed for trial; clients are project records, not isolated tenant accounts. Multi-tenant client access is future work.
- `Europe/London` is a proposed operational timezone, not a client-confirmed requirement. Saturday–Friday week and Wednesday–Friday reminder pattern are agreed product requirements.
- Default profile reminder cadence 90 days is agreed; follow-up/stale thresholds, weekly payout day, monthly payout day and approval window are proposed configurable defaults. Confirm commercial/legal rules before real payouts.
- Project managers and promoted experts receive scoped permissions; ops still owns the original recruitment/onboarding workflow. Final delegation limits, contract authority and finance separation should be confirmed with the team.
- Communication clarity is a separate job-relevant report dimension; filler/repetition observations are descriptive and do not decide eligibility. Actual task performance and speech ability are not inferred from transcript alone.
- Exact model IDs, regional access, model costs, AI accuracy, latency and production privacy requirements need live verification. No implementation or benchmark results are asserted in this note.
- Next: implement P0; measure extraction/matching quality, add staffing and support features, stage on AWS and harden access/data policies; then integrate real speech, identity, e-signature, payments and external performance feeds as justified.

## 20. As-built refinement (final PR)

The build added three modules on top of sections 1 to 19; [ARCHITECTURE_NOTE.md](ARCHITECTURE_NOTE.md) has the
as-built details and [PR3_GAP_ANALYSIS.md](PR3_GAP_ANALYSIS.md) the gap analysis.

- **Shared compliance policy service** (platform > project > assessment > proposal, versioned, structured findings),
  used at publication, start, submission, onboarding and staffing ([ADR 0007](adr/0007-shared-compliance-policy-and-integrity.md)).
- **Proposals**, a workflow separate from qualification and task work ([ADR 0008](adr/0008-proposals-separate-from-qualification.md)).
- **Submission integrity** signals for human review only; the AI-content detector is disabled by default.
- Payments separate the calculation (hourly, per accepted task, fixed) from the frequency (weekly, monthly, on
  acceptance); task-platform hours are unverified until a second ops user (not the one who entered or imported the record) confirms them when approving.
