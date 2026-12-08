# Final handover

Release-readiness audit of `main` at the end of the work trial (8 December 2026). The audited code is `main` at
`d5d4a6e` (PR #7 merged) plus the unmerged README PR #8 (`f009474`) and the fixes in this PR. No feature or
architectural change was made in this audit: only confirmed defects were fixed, each with a regression test.

**Status in one sentence:** a working, demonstrable trial build of both portals on one backend, tested end to end with
synthetic data. It is **not** production-ready and makes no regulatory-compliance claim; what would be needed is listed
under [Production-readiness requirements](#production-readiness-requirements).

Contents: [Implemented features](#implemented-features) · [Test results](#test-results) ·
[Defects fixed in this audit](#defects-fixed-in-this-audit) · [Demonstration](#demonstration) ·
[Architectural decisions](#architectural-decisions) · [Known limitations](#known-limitations) ·
[Production-readiness requirements](#production-readiness-requirements)

## Implemented features

Status values: **Done** (built and covered by automated tests), **Experimental** (built, off by default, checked with
real providers on a developer PC only), **Simulated** (works against a labelled mock), **Boundary only** (disabled
adapter and documented contract), **Not built**.

| Area | What a user can do | Status | Main code | Automated evidence |
| --- | --- | --- | --- | --- |
| Public job board and search | Browse and search published jobs (synonyms, typo correction); internal and invite-only jobs hidden from those who may not see them | Done | `jobs`, `sourcing/access.py` | `test_search.py`, `test_sourcing.py`, `journey.spec.ts` |
| Registration, sessions, roles | Register, sign in, CSRF-checked mutations, expert/ops/admin roles | Done | `auth`, `core/security.py` | `test_journey.py`, `test_reliability.py` |
| CV parsing and profile | Upload a CV (PDF/DOCX); fields prefilled with supporting quotes; expert confirms; unknown CVs get no invented analysis | Done (fixture by default, live via OpenRouter) | `experts`, `integrations/ai` | `test_journey.py`, `profile-confirmation.spec.ts`, `evals.cv_extraction` |
| Applications and assessments | Apply, timed quizzes and written tasks, server drafts, declarations, auto-marking, AI-suggested grading reviewed by a person, attempt limits and grants | Done | `applications`, `assessments` | `test_assessment_intelligence.py`, `test_grading_rubric.py`, `test_invariants.py`, `four-eyes.spec.ts` |
| Assessment builder | Draft and publish immutable versions, AI-generated drafts, reference files, pilot reviews | Done | `assessments` | `test_assessment_intelligence.py`, `compliance.spec.ts` |
| Compliance policy | Platform > project > assessment > proposal hierarchy, declarations, permitted tools, structured findings; compliance workspace with templates and custom requests | Done | `compliance/policy.py`, `compliance/workspace.py` | `test_compliance_integrity.py`, `test_compliance_workspace.py`, `compliance.spec.ts` |
| Submission integrity | Signals (duplicates, similarity, profile inconsistency), follow-ups, expert responses, human decisions; never an automatic penalty | Done (detector adapter disabled) | `integrity` | `test_compliance_integrity.py` |
| Onboarding | Platform offer, identity document review by a person, typed-name MSA signature with version and hash | Done (manual identity check) | `onboarding` | `test_journey.py`, `journey.spec.ts` |
| Projects, ranking, staffing | Projects, deterministic ranked matches with coverage, presets/filters/compare, invitations, terms, assignment with 409 `blocked_by`, audited admin overrides | Done | `projects`, `intelligence` | `test_ranking.py`, `test_journey.py`, `override.spec.ts` |
| Weekly availability and capacity | Saturday-to-Friday weeks (Europe/London), commitments, allocations, reservations, spare hours, prompts and reminders, availability reviews | Done | `workforce` | `test_workforce.py`, `final-product.spec.ts` |
| Staffing requests and expert acceptance | Hourly and per-task staffing requests, opportunity cards, interest, offers with reservations, acceptance without overfilling | Done | `workforce/interest.py` | `test_staffing_interest.py`, `test_task_based.py`, `project-scope.spec.ts`, `task-based.spec.ts` |
| Project-scoped operations | Ops see only assigned projects, delegated platform permissions, switcher, revocation on next request | Done | `access` | `test_project_scope.py`, `test_pr6_round*.py`, `project-scope.spec.ts` |
| Sourcing and referrals | Campaign/agency/referral links per job, visits, funnel, referral credit per job/project | Done | `sourcing` | `test_sourcing.py` |
| Project Hub and support assistant | Rubric, FAQ, announcements, payment policy; read-only assistant with citations and a human handoff | Done | `hub`, `assistant` | `test_hub_assistant.py`, `final-product.spec.ts` |
| Restricted assistant | Independent-work mode during assessments, interviews and proposals; guard check; fails closed | Done | `assistant` | `test_restricted_assistant.py`, `evals.restricted_assistant` |
| Earnings and payouts | Work records, four-eyes approval, payouts per currency (recorded, never executed), feedback | Simulated (task platform is a labelled mock) | `earnings` | `test_earnings.py`, `four-eyes.spec.ts` |
| Async interviews and interview library | Versioned interviews, catalogue, written and recorded answers, AI score suggestions on text only, human decision | Done | `interviews` | `test_interviews.py`, `test_interview_library.py`, `connected.spec.ts` |
| Live AI voice interviews | Setup check, Daily call with an AI interviewer (Deepgram STT/TTS, Haiku 5.5 via OpenRouter), captions, server timer, transcript, per-question evaluation, ops review; camera local only, never recorded or analysed | Experimental, off by default | `interviews`, `backend/live_agent`, `components/live-interview.tsx` | `test_live_interview_api.py`, `test_live_interviews.py`, `test_live_pipeline.py`, `test_interview_analysis.py`, `live-interview.spec.ts`, `live-mic.spec.ts` |
| Notifications | In-app bell, scoped to projects and platform permissions, mutable per kind | Done (no email) | `notifications` | `test_project_scope.py`, `test_pr6_round15.py` |
| AI usage log | Model calls logged with capability, model, prompt version, tokens, cost and latency; per-capability model settings. Gaps: a CV extraction with invalid output can fail before it is logged, and live interviews log one aggregate per call without cost or latency | Done (not a complete billing record) | `ai_usage` | `test_ai_providers.py`, `test_compose_model_settings.py` |
| Ashby, Deel, Pangram | Adapters and contracts | Boundary only | `integrations` | n/a |
| Email (SES), retention and subject-access export, PM/reviewer workspaces, IaC | n/a | Not built | n/a | n/a |

The PR #6 implementation matrix (project scope, permissions, ranking, compliance builder, task-based projects) is in
[PROJECT_SCOPE.md](PROJECT_SCOPE.md#implementation-matrix).

## Test results

### Executed in this audit

| Check | Where | Result |
| --- | --- | --- |
| Backend suite (`pytest -q`) on `f009474` | Cloud container, Postgres 16 + pgvector | **445 passed, 1 skipped** (6 min 14 s). The skipped file is `test_live_pipeline.py`, which needs `requirements-live.txt` |
| `tests/test_live_pipeline.py` with `requirements-live.txt` installed | Cloud container, separate venv | **11 passed** |
| New audit regression tests (`tests/test_release_audit.py`) | Cloud container | **4 passed**; each fails without its fix |
| Backend suite again on this PR's code | Cloud container | **448 passed, 1 skipped** (5 min 55 s) |
| Web TypeScript check (`npm run lint` = `next typegen && tsc --noEmit`) | Cloud container | **Pass** (no ESLint is configured, see limitations) |
| Production web build (`next build`) | Cloud container | **Pass**, before and after the fixes |
| Full Playwright suite on a freshly seeded database (fixture AI, `LIVE_INTERVIEW_TRANSPORT=fixture`) on `f009474` | Cloud container, Chromium | **52 passed, 0 skipped, 0 flaky** (1.5 min), including both live-interview specs |
| New Playwright regressions (`e2e/release-audit.spec.ts`) | Cloud container | **2 passed**; each fails without its fix |
| Full Playwright suite again on this PR's code, new fresh database | Cloud container, Chromium | **53 passed** (1.5 min) |
| Migrations from an empty database to head (`0017`), full downgrade to base, upgrade to head again | Cloud container | **Pass**; only `alembic_version` remains after the downgrade |
| Upgrade from the previous release (PR #5 merge `c54506f`, schema `0012`, seeded with that release's demo data) with `seed --scoped --migrate`, run twice | Cloud container | **Pass** (idempotent); then every parameterless GET route as 9 demo users (6 ops roles, 3 experts): **0 server errors** |
| `alembic check` (models vs migrations) | Cloud container | Found one drift, fixed (see below); now clean, guarded by a test |
| Page sweep: crawl of every primary page reachable from each role's home (guest, two experts, admin ops, Atlas-only ops, compliance owner), desktop 1440 px and iPhone 13, light and dark; console errors, failed requests, stuck loading indicators, horizontal overflow, "undefined/NaN/null" text | Cloud container, fresh seed | 6 roles x 4 variants, 12 to 70 pages each, 612 screenshots. **One defect** (below). Expected and handled: guests' `GET /auth/me` 401, and a 403 on payouts for users without `finance.manage`, which the page explains. No overflow, stuck loaders or broken text found |
| Data isolation probe: ids readable by one user requested as another | Cloud container, fresh seed | Expert to expert (both directions): **0** readable. Ops Atlas to Meridian and back: experts outside the caller's projects return the designed talent-discovery summary only (no email or contact details); shared assessment and interview library records are readable by design. Expert to ops routes: **0** readable |
| Live AI capability eval (`evals.live_capabilities`) on `f009474` | Developer PC, OpenRouter, Claude Haiku 5.5 | **7 of 7 capabilities valid**, required checks passed; interview evaluation scored 4 dimensions and 2 questions, **no 502 and no output error** |
| Restricted assistant eval (`evals.restricted_assistant`) on `f009474` | Developer PC, OpenRouter | Missed refusals 0/10 and 0/10, leakage 0, false refusals 1/10 and 0/10; **one required check failed** (`jd_draft`, fixed below) |
| Restricted assistant eval on merged main (`999f3b7`, includes the `jd_draft` fix) | Developer PC, OpenRouter, Claude Haiku 5.5 | **All required checks passed**, including `jd_draft`. Missed refusals 0/10 and 0/10, leakage 0, false refusals 0/10 (assessment mode) and 1/10 (interview mode, the same indemnity-clause question). An earlier run on the same code hit repeated OpenRouter 429s: three calls returned 502 `ai_unavailable` after retries |
| Live AI capability eval on merged main (`999f3b7`) | Developer PC, OpenRouter, Claude Haiku 5.5 | **7 of 7 capabilities valid**, required checks passed; interview evaluation scored 4 dimensions and 2 questions, **no 502 and no output error**. Two earlier runs each stopped at assessment generation with a 502 `ai_unavailable` (one truncated answer, one after 429s); see limitations |
| Live AI interview with Daily, Deepgram and OpenRouter on a freshly seeded separate stack | Developer PC | **Not run**: the person deferred the spoken test |

### Not run, or only partly covered

- **Microphone switching between two real microphones, camera permission refusal, reconnect, early end and time
  expiry on a real Daily call** need a person at a machine with providers. The switching logic is covered against a
  controlled Daily stand-in (`live-mic.spec.ts`, 19 cases) and the rest with the fixture transport
  (`live-interview.spec.ts`). The spoken test on a real call was deferred by the person and has not been run.
- **Bedrock** (the AWS production AI path) was never called: no AWS credentials in any build environment.
- **S3/SQS on AWS**: adapters tested against an emulator and MinIO/ElasticMQ only.
- **Load, soak, security penetration testing, accessibility audit with assistive technology, cross-browser testing
  (Firefox, Safari)**: not done. The page sweep and Playwright use Chromium only.
- **Docker Compose fresh build in the cloud container**: not repeated in this audit; the fresh-seed Compose stack was
  built and checked on the developer PC (all containers healthy, migrations at head, seed complete).

## Defects fixed in this audit

| Defect | How it was found | Fix | Regression test |
| --- | --- | --- | --- |
| A project-scoped ops user opening a public job page saw *Manage this job* for jobs outside their projects (for example evergreen jobs without `talent.manage`); the link led to "Job not found" | Page sweep (Atlas-only ops, every variant) | The public job response carries `can_manage`, computed with the same rule as `GET /ops/jobs/{id}`; the page shows the link only then, otherwise says the job belongs to a project they don't manage | `test_public_job_says_whether_staff_can_open_it_in_ops`, `e2e/release-audit.spec.ts` |
| The AI job-description draft wrote the pay range and "no minimum work volume is guaranteed" into the free-text commitment field (3 of 5 live drafts), against the rule that pay text comes only from the pay fields | Live restricted-assistant eval on the PC | The commitment line is built from `weekly_hours` only (empty when no hours are given), like the pay line; the prompt (now `jd-draft-v2`) forbids pay and hours wording | `test_jd_draft_commitment_comes_from_the_hours_field_not_the_model` |
| The new-job page sent `weekly_hours: null` to the AI draft, so the drafted commitment was always empty there | CodeRabbit on this PR | The page sends the hours entered on the form; the draft prompt lets required step names that mention a duration through unchanged | `e2e/release-audit.spec.ts` (new-job draft), `test_jd_draft_prompt_keeps_required_step_names_that_mention_a_duration` |
| The expert search GIN index existed in migration `0001` but not on the model, so an autogenerated migration would have dropped it | `alembic check` | Index declared on `ExpertProfile` | `test_models_match_the_migrated_schema` |

## Demonstration

Everything is synthetic. Start the stack with `docker compose up --build` (see the [README](../README.md#quick-start-docker-no-aws-account-needed));
it seeds an empty database. The demo password for every account is `demo1234`, and the sign-in page has one button per
demo account.

| Login | Role |
| --- | --- |
| `ops@aptura.dev` | Admin, every project |
| `ops.atlas@aptura.dev`, `ops.meridian@aptura.dev` | Ops for one project |
| `ops.multi@aptura.dev` | Ops for two projects plus the talent pool |
| `compliance@aptura.dev` | Compliance owner |
| `finance@aptura.dev` | Second approver for work records, payouts |
| `maya.chen@example.com`, `daniel.okafor@example.com`, `tom.becker@example.com` | Experts |

A 15-minute path through both roles:

1. **Guest to expert:** register, upload `backend/seed/samples/cvs/alex-morgan-cv.pdf`, confirm the profile, apply to
   *Software Engineers: AI code evaluation*, take the quiz.
2. **Ops:** review Alex (parsed CV, quiz score), accept into the pool, send an offer; the expert accepts, uploads an ID,
   ops verify, the expert signs the MSA.
3. **Ops:** *Projects → Atlas → Ranked matches*, invite, assign; try an expert who isn't ready to see `blocked_by`.
4. **Expert Daniel:** weekly availability and the extra-hours offer; *Projects → Atlas* hub; *Help* assistant.
5. **Expert Maya:** *Additional work opportunities* (Atlas hourly, Vela per task).
6. **Ops scope:** sign in as `ops.atlas` (Atlas only) and `ops.multi` (switcher).
7. **Interviews:** Tom answers and submits his async interview; then ops open it. In the default fixture mode there
   are no AI-suggested scores, so ops score it by hand and decide; with a configured provider, *Evaluate* fills
   suggestions for a person to accept or change.
8. **Earnings:** Daniel's simulated earnings; four-eyes approval as `finance@aptura.dev`.

The full scripts are in the README: [Demo script](../README.md#demo-script-two-browser-windows-one-normal-one-private),
[Final-product walkthrough](../README.md#final-product-walkthrough), PR #5, #6 and live-interview sections. Live AI and
live interviews need provider keys and an isolated stack: [README Live AI](../README.md#live-ai) and
[live-interviews.md](live-interviews.md).

## Architectural decisions

- **Modular monolith:** one FastAPI service with domain modules, one worker sharing the code, one Postgres 16 with
  pgvector and full-text search; transactional outbox to SQS (or a DB-claimed queue locally). [ARCHITECTURE_NOTE.md](ARCHITECTURE_NOTE.md)
- **Next.js is presentation only:** no server actions, route handlers or database access; `/api/*` is a same-origin
  proxy. [ADR 0001](adr/0001-keep-nextjs-as-presentation-layer.md)
- **AI providers are configurable per capability:** fixture by default and labelled, OpenRouter for the trial, Bedrock
  for AWS; separate embedding spaces; calls logged in `ai_calls` (with the gaps listed in the feature table). [ADR 0002](adr/0002-ai-providers-and-embedding-spaces.md)
- **Deterministic ranking:** fit over known features with coverage shown; mandatory requirements are guards, not points.
- **Operational week and capacity ledger:** Saturday to Friday in Europe/London; totals, commitments, allocations,
  reservations and spare kept separate. [ADR 0003](adr/0003-operational-week-and-capacity-ledger.md)
- **AI never decides:** grading, interview scores, integrity signals and drafts are suggestions a person accepts;
  the assistant is read-only and can hand off. [ADR 0004](adr/0004-read-only-support-assistant.md),
  [ADR 0006](adr/0006-reduced-scope-async-interviewer.md), [ADR 0009](adr/0009-restricted-assistant-mode.md)
- **One compliance policy service** for every safeguard. [ADR 0007](adr/0007-shared-compliance-policy-and-integrity.md)
- **Proposals separate from qualification; versioned, immutable interview and assessment versions.**
  [ADR 0008](adr/0008-proposals-separate-from-qualification.md), [ADR 0010](adr/0010-versioned-interview-library.md)
- **Simulated task platform behind an interface.** [ADR 0005](adr/0005-earnings-and-mock-task-platform.md)
- **Project-scoped operations** enforced on the server for every ops request. [ADR 0011](adr/0011-project-scoped-operations.md)
- **Live interviews in a separate agent process** (Pipecat), camera never sent, no recording, no voice or emotion
  inference. [live-interviews.md](live-interviews.md)
- **Migrations are additive and reversible**; rules that must not regress are listed in [INVARIANTS.md](INVARIANTS.md)
  and tested.

## Known limitations

- **Live AI interviews are experimental:** checked only with synthetic interviews by the developer; not approved for
  real candidates. Provider reconciliation gaps (an orphan Daily room if a commit fails after room creation) and the
  evaluation lock trade-off are documented in [live-interviews.md](live-interviews.md#limitations).
- **Restricted assistant over-caution:** in the live eval it refused one legitimate general question ("what is an
  indemnity clause?") during a legal assessment. This is the chosen side to err on and is tracked, not failed.
- **Provider failures surface as a retryable 502:** rate limits (429) are retried, and a 502 `ai_unavailable` is
  returned once the retries run out; a truncated answer (`AIOutputTruncated`) fails at once without a retry. The
  requested record (for example the assessment draft) is not created, but the failed call stays in the `ai_usage`
  records with any usage and cost reported. The restricted assistant is the exception: it answers from the approved
  help text (`error_fallback`) instead of returning a 502. In the final live evals a 502 happened in 3 of 5 runs before
  a clean pass. Production needs provider quotas sized for traffic and, for long-running steps such as assessment
  generation, a queued retry instead of an immediate error.
- **Earnings use a simulated task platform**; payouts are recorded, never executed; no bank details stored.
- **No email:** notifications are in-app only. Cross-portal updates use 4 to 5 second polling.
- **Identity checks are manual; signatures are typed-name** with version and hash, not a qualified e-signature.
- **Integrations (Ashby, Deel, Pangram) are disabled adapters.** Similarity is word overlap, so paraphrase is not caught.
- **Web lint is TypeScript only:** `npm run lint` runs `next typegen` and `tsc --noEmit`; no ESLint rules are configured.
- **Scoped ops UI:** a user without `finance.manage` still sees the *Prepare closed periods* button on Earnings; the
  API refuses it with an explanation shown on the page.
- **Documented review trade-offs** from earlier PRs (stale SQS dispatches, demo reset scope, grant racing a final review,
  draft overwrite across tabs, Hub file cleanup and others) are listed in
  [ARCHITECTURE_NOTE.md](ARCHITECTURE_NOTE.md#known-limits) and [PROJECT_SCOPE.md](PROJECT_SCOPE.md#upgrades-and-rollbacks).
- **Seed data:** audit timestamps are all "today" because the seed runs through the API.

## Production-readiness requirements

None of these is done. They are the minimum before real experts or candidates use the system:

1. **Infrastructure as code and environments:** the CDK (or Terraform) stack for the AWS mapping in
   [ARCHITECTURE_NOTE.md](ARCHITECTURE_NOTE.md#aws-mapping), separate staging and production accounts, secrets in
   Secrets Manager with task IAM roles, RDS Multi-AZ with automated backups and a tested restore.
2. **CI:** run the backend suite, `alembic check`, the web type check and build, and Playwright on every PR; block merges
   on failures; add ESLint.
3. **Bedrock path verified** end to end in the target region (EU inference profile), with model access, quotas and
   per-capability costs measured, plus the CV extraction and restricted-assistant evals re-run on it.
4. **Data protection:** a DPIA covering CVs, identity documents and AI processing; retention and erasure jobs;
   subject-access export; processor agreements with every AI and speech provider used; records of processing.
   [COMPLIANCE.md](COMPLIANCE.md) lists the gaps.
5. **Live interviews:** legal review of AI interviewing for each hiring jurisdiction (consent wording, the written
   alternative, human review), accent and accessibility testing of speech recognition, a provisioning record before the
   Daily call, load testing of the agent, and a decision on whether the feature is used at all.
6. **Security:** an external penetration test, dependency and container scanning, rate limiting on sign-in and AI
   endpoints, MFA or SSO for staff, and audit-log export.
7. **Operations:** monitoring and alerting (API errors, queue age under 30 minutes, DLQ depth, AI cost), structured
   logs to CloudWatch, on-call runbooks, and the rollback procedures in PROJECT_SCOPE.md rehearsed in staging.
8. **Integrations the business needs:** a real `TaskPlatformProvider`, SES email, and identity verification and
   e-signature providers if typed-name signatures and manual ID review are not acceptable.
9. **Accessibility and browsers:** a WCAG 2.2 AA audit with assistive technology, and testing in Safari and Firefox.
