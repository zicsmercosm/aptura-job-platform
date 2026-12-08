# Aptura expert sourcing platform

One backend, two front doors: an **expert portal** (browse jobs, apply with a CV, take assessments, onboard, see projects)
and an **ops back-office** (publish jobs, review applicants and assessments, onboard, rank and staff experts, keep each
expert's full history). The final product adds assessment building with compliance notices, weekly availability and
staffing, internal opportunities and sourcing links, a Project Hub with a read-only support assistant, earnings and
payouts from a simulated task platform, and asynchronous interviews with human decisions. Later additions:
project-scoped operations (ops users see only their assigned projects, staffing interest, hourly and per-task
projects; [docs/PROJECT_SCOPE.md](docs/PROJECT_SCOPE.md)) and **experimental** live AI voice interviews, off by
default ([docs/live-interviews.md](docs/live-interviews.md)). Built for the work trial; the full design is in
[docs/architecture.md](docs/architecture.md) and the as-built summary is in
[docs/ARCHITECTURE_NOTE.md](docs/ARCHITECTURE_NOTE.md). Decisions are recorded in [docs/adr](docs/adr).

**Handover:** [docs/FINAL_HANDOVER.md](docs/FINAL_HANDOVER.md) has the feature matrix, the release-audit test results
(what was run and what was not), demo instructions, known limitations and what production would still need. This is a
trial build tested with synthetic data; it is not production-ready.

## Quick start (Docker, no AWS account needed)

```bash
cp .env.example .env          # optional, defaults work offline
docker compose up --build     # first build takes a few minutes
```

Open **http://localhost:3000**. The API container migrates and seeds demo data on first start (safe to repeat).

MinIO no longer publishes `minio/minio` or `minio/mc` to Docker Hub or Quay, so Compose uses Chainguard's MinIO image
(`cgr.dev/chainguard/minio`), which includes `mc`. If port 5432 is taken on your machine, set `POSTGRES_HOST_PORT` in `.env`.

| | |
|---|---|
| Ops admin, Olivia Patel (sees every project; can override eligibility blockers with a reason) | `ops@aptura.dev` / `demo1234` |
| Second ops user and approver, Marcus Reid | `finance@aptura.dev` / `demo1234` |
| Project-scoped ops and compliance users | see [Project-scoped operations](#project-scoped-operations-pr-6) |
| Expert (fully onboarded, with history) | `maya.chen@example.com` / `demo1234` |
| Any other seeded expert | `<first>.<last>@example.com` / `demo1234` (e.g. `tom.becker@example.com`) |
| API docs | http://localhost:8000/docs |
| MinIO console | http://localhost:9001 (`minioadmin` / `minioadmin`) |

Sample CVs for the live demo are in [`backend/seed/samples/cvs/`](backend/seed/samples/cvs):
`alex-morgan-cv.pdf` and `elena-petrova-cv.docx` parse into full profiles with analysis;
`unknown-cv.pdf` has no fixture, so it shows the honest fallback (keyword matches only, no invented analysis).

Reset the demo data (database, uploaded files and queue). Stop the app first so nothing is in flight:

```bash
docker compose stop web worker api live-agent   # live-agent only matters if the `live` profile is running
docker compose run --rm api python -m seed --reset
docker compose up -d
```

If a reset fails partway, keep the API stopped and run it again until it succeeds: uploaded files may already be gone
while database rows still point at them. The Compose entrypoint refuses to serve a half-reset demo, but a direct
`uvicorn` launch does not check.
For a clean slate including volumes: `docker compose down -v && docker compose up --build`.

Demo accounts are only created when `SEED_DEMO=1` and `ENVIRONMENT=local` are both set explicitly (Compose sets them for
the `api` service); the image's default command never seeds otherwise. Seeding only writes to an empty database, and `--reset` only touches a database carrying the seeder's own start marker (an email match is not enough), and it refuses to empty a bucket or drain a queue unless S3 and SQS point at the local MinIO and ElasticMQ hosts. All host ports bind to `127.0.0.1`.

### Without Docker

Needs Python 3.12+, Node 22+, Postgres 16 with pgvector.

```bash
cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
export ENVIRONMENT=local DATABASE_URL=postgresql+psycopg://app:app@localhost:5432/expert_sourcing STORAGE_BACKEND=local QUEUE_BACKEND=db
SEED_DEMO=1 .venv/bin/python -m seed --reset
.venv/bin/uvicorn app.main:app --port 8000 &      # API
.venv/bin/python -m app.workers.main &            # worker (CV parsing, embeddings, grading)
cd ../apps/web && npm ci && npm run dev           # http://localhost:3000
```

## Demo script (two browser windows: one normal, one private)

1. **Ops** (`ops@aptura.dev`): the dashboard shows what needs attention. Open *Jobs → Software Engineers: AI code evaluation*:
   an evergreen job with pay and a 5-question Python quiz.
2. **Guest**: open http://localhost:3000, find the job, *Register*, then *Set up my profile*. Upload `alex-morgan-cv.pdf`.
   Within a couple of seconds the form fills from the CV, each skill with the quote that supports it. Confirm, then apply.
3. **Expert**: take the quiz (it's timed, autosaves, and answer keys never reach the browser). The application moves to *Under review*.
4. **Ops**: refresh the job. Click Alex: parsed CV, AI analysis with source label, flags to check, quiz score. *Accept into pool* → *Send offer*.
5. **Expert**: *Onboarding* → accept offer → upload an ID (any PDF/PNG/JPEG) → **Ops** *Onboarding* board → *View* and *Verify* →
   **Expert** signs the MSA (typed name must match the profile; the signed version and hash are recorded).
6. **Ops**: *Projects → Atlas* → *Ranked matches*. Each expert has a fit score, how much evidence it rests on (coverage),
   per-feature bars and plain reasons. Mandatory skills and minimum years are filters, not points. Invite Alex.
7. **Expert**: *Projects* → accept terms. The Atlas project test is the same Python quiz version, so the earlier pass carries over.
   **Ops**: *Team → Assign*. Try assigning someone who isn't ready to see the exact blockers (HTTP 409 with `blocked_by`).
   Assignment re-checks everything against current data: accepted terms, project tests still passed and not expired,
   mandatory skills and minimum years on the current profile, onboarding and capacity. Missing skills or too little /
   unrecorded experience can be overridden by an admin with a written reason; the override is stored on the
   membership and in the expert's timeline. Nothing else can be overridden.
8. **Re-apply**: sign in as Maya. *Python Code Reviewer: Project Atlas* shows her quiz as already done: **Apply in one click**.
9. **History**: *Talent pool → Carlos Mendez*: removed from Atlas with a reason, still in the pool with his full timeline.
   *Jon Smyth* is flagged as a possible duplicate of *John Smyth* (same CV, similar email).
10. Toggle light/dark mode from the header.

### Final-product walkthrough

Seeded with fixture AI and simulated task-platform data; everything is fictional. A second ops user,
`finance@aptura.dev` (same password), exists because work records and payouts need someone other than the person who
entered them to approve.

1. **Expert: weekly availability.** Sign in as `daniel.okafor@example.com`. The home page shows next week's hours
   (Saturday to Friday, UK time): 15 h committed to Atlas, 5 h spare, and an urgent **offer of extra hours**. Accept it.
   To see the Wednesday, Thursday or Friday banner on any day, open `/expert?preview_phase=prompt` (or `reminder`,
   `urgent`); this works in local and demo environments only. To send the scheduled prompts for a chosen instant without
   changing the clock: `docker compose exec api python -m app.modules.workforce.scheduler --at 2026-12-09T09:00:00Z`.
   Running it again for the same instant sends nothing twice.
2. **Ops: capacity.** *Capacity* shows total, committed, allocated, reserved and spare hours separately. Dr Priya Raman
   lowered her hours below her Meridian commitment, so she is in the review list: resolve it with a note.
3. **Expert: Project Hub and assistant.** *Projects → Atlas* shows the rubric, FAQ, announcement and payment policy.
   Open **Help** and ask "How many hours am I committed to next week?": the answer cites its sources, is labelled
   ("AI answer" with a live model, "Fixture answer" without one), and always offers a person. During an assessment it switches to restricted mode.
4. **Sourcing.** *Sourcing* lists campaign and agency links with visits from real link events, and the funnel by channel.
   *Senior reviewers: Atlas extension* is an internal job: Daniel sees it, a new sign-up does not. Lucas has an invitation
   to the Atlas job; Maya has a referral link.
5. **Earnings.** Daniel's *Earnings* shows imported weeks labelled **Simulated**, one paid payout with its external
   reference, ops feedback, and Atlas's weekly payment policy. *Ops → Earnings* shows the four-eyes rules: Olivia cannot
   approve a record she entered; sign in as `finance@aptura.dev` to approve. Weeks with no task-platform data show as
   unavailable, not zero.
6. **Interviews.** *Ops → Interviews*: Tom Becker has an async interview waiting. Sign in as `tom.becker@example.com`,
   answer in writing or record audio, submit. Back in ops, *Evaluate* (AI suggestions; written answers only, four separate
   dimensions; fixture mode gives none), then record the decision with a reason.

7. **Assessment declarations and drafts.** Start any published assessment as an expert: answers save to the server as
   you type (resume on another device), and **Review and submit** opens a confirm step with the required declarations
   (independent work, confidentiality, any project ones). Submitting without them is blocked with a finding that names
   the policy, version and field, and your answers are kept. Written answers are also scanned for things that look like
   an IBAN, card number, sort code or labelled ID-document number; this is pattern detection that catches common
   formats, not a guarantee that no such data gets through.
8. **Proposals (separate from qualification).** Sign in as `grace.mwangi@example.com` → *Proposals* → *Lexicon legal
   briefs*. Each form shows its guidance (purpose, what a strong proposal covers, generic examples, permitted tools,
   limits and deadline) and a progress bar; file fields upload through the same storage as assessment files. Drafts
   save on the server, a passed deadline blocks starting and submitting (the draft is kept), and she may have at most two
   open proposals (across all forms). While the draft is open, *Help* shows the independent-work notice and only explains
   instructions, deadlines and the platform; requests to write or improve the brief are refused, by rule, before any
   model call. *Ops → Proposals* decides a proposal; approval never grants a qualification.
9. **Submission integrity.** *Ops → Integrity review* lists a seeded **similar answers** signal between Maya's and Priya's
   Lexicon proposals. Ops can add notes, suggest follow-up questions (fixture or Haiku 5.5; ops review them before
   sending), share the signal with the expert, and record a decision with a reason. The expert answers under *Reviews of
   my work*. Nothing is penalised automatically and there is no overall integrity score.
10. **Compliance.** *Ops → Compliance* shows the platform-mandatory policies, the integration boundaries (Ashby, Deel and
    the AI-content detector are disabled) and the ops compliance assistant. Each project has a *Compliance policy* tab
    (versioned; cannot weaken platform rules) and a *Proposal forms* tab. The invite modal sets the pay calculation
    (hourly, per accepted task, fixed); hourly records imported from the task platform show **Hours unverified** until
    a second ops user confirms them while approving (for example `finance@aptura.dev`).

Other seeded states to show: a written clinical answer waiting for manual grading (*Assessment reviews*), an expert auto-rejected
after using both quiz attempts, an offer not yet accepted, an ID awaiting verification, an unsigned MSA, an unconfirmed profile.

### Connected expert and operations experience (PR #5)

On a fresh seed (or after `python -m seed --connected` on an existing one, see below):

11. **Application workspace.** As `maya.chen@example.com`, *Applications → Software Engineers*: the next step, a
    timeline, each assessment and interview step at the version required when she applied, pay shown as **advertised
    range, not an offer** next to the accepted platform offer, onboarding status and, at the bottom, a referral link
    (never on invite-only jobs). Evergreen jobs say that acceptance joins the pool and does not promise a project.
12. **Project Hub.** *Projects → Atlas* has Overview, Onboarding (platform steps done once vs this project's steps),
    Resources, Qualifications, Earnings and Support tabs. Accepted terms keep their history; nothing promises hours.
13. **Restricted assistant.** Start any assessment or the Lexicon proposal, then open *Help*: the backend decides the
    mode and the panel shows "Independent-work mode is active…". Answers, refusals, handoffs and errors look different.
14. **Interview library.** *Ops → Interview library* lists versioned interviews (Python code review is in the expert
    catalogue, Clinical safety is invitation-only). Published versions are read-only; a new draft can be generated with
    AI (off-competency and protected-characteristic questions are dropped and shown) and must be reviewed. Jobs and
    projects pick required interview versions; switching versions is an explicit, audited transition. Experts start
    catalogue interviews under *Interviews*; timed ones have a server deadline, autosave and optional adaptive
    follow-ups.
15. **Job descriptions.** *Ops → Jobs → New* has a structured description editor with a candidate preview and an
    optional AI draft; a job built from an AI draft can't be published until someone ticks *I reviewed this*.
16. **Ops tools.** *Integrity review* filters by project, kind and status and groups by project. *Compliance* has a
    subject picker and deep links from assessments and proposals; the ops assistant knows which page it was opened from.
    *Settings* holds profile, appearance (theme, reduced motion) and notification mutes.

**Adding PR #5 demo data to a database that was seeded before it** (additive only, never resets; also adds the
experimental live interview to the library if it is missing, so it is safe to rerun):

```bash
docker compose run --rm api python -m seed --connected --migrate
```

A database seeded before PR #5 needs this and then the PR #6 command below. A fresh seed already includes both.

### Project-scoped operations (PR #6)

Ops users now see only the projects an admin assigned to them; `ops@aptura.dev` is the admin and sees everything.
Synthetic logins (demo password): `ops.atlas@aptura.dev` (Atlas only), `ops.meridian@aptura.dev` (Meridian only),
`ops.multi@aptura.dev` (both, plus the general talent pool), `ops.unassigned@aptura.dev` (no projects: empty state) and
`compliance@aptura.dev` (reviews compliance templates and custom requests). Marcus (`finance@aptura.dev`) handles payouts.

1. **Switcher.** Sign in as `ops.multi`, switch between Atlas and Meridian in the header (or the mobile menu): every page
   and the assistant follow the selected project.
2. **Team access.** As the admin, *Administration → Team access*: assign or revoke a project (with a reason) and grant
   platform permissions. The other user's next request reflects it.
3. **Compliance.** *Compliance* with a project selected: locked platform safeguards, approved templates, a preview of
   what experts will see, publish a new version, or send a custom request to `compliance@aptura.dev`.
4. **Ranking.** A project's *Ranked matches*: presets, custom weights, filters, sort and a side-by-side comparison.
5. **Additional work.** Atlas has an urgent 400-hour staffing request. Sign in as `maya.chen@example.com`: the
   *Additional work opportunities* card sits next to availability; enter hours to see the estimate, then say you're
   interested. Ops see responses on the staffing request.
6. **Task-based projects.** *Vela: per-task code review* is paid per task: ops set how long one task takes (8–15
   minutes) and asked for 500 tasks next week. Maya's card shows the range of tasks that fit her spare time and the
   earnings range; *New project* has a pay basis (per hour or per task) with min and max minutes per task.
7. **Quick sign-in.** The sign-in page has one button per demo account: pressing it fills in the email and password,
   then press *Sign in*.

Details and the feature and permissions matrix: [docs/PROJECT_SCOPE.md](docs/PROJECT_SCOPE.md).

**Adding PR #6 demo data to an existing database** (additive only, never resets; applies migrations 0013–0017, adds the
task-based Vela project and assigns the existing demo ops accounts to their projects; safe to rerun, including after
an interrupted run):

```bash
docker compose run --rm api python -m seed --scoped --migrate
```

### Live AI interviews (experimental, PR #5 and #7)

Off by default. The seed adds *FP&A live conversation (experimental)* to the interview catalogue; while the feature is
off, its page explains that and offers the written timed format. To try it:

- **Without providers:** set `LIVE_INTERVIEW_ENABLED=true` and `LIVE_INTERVIEW_TRANSPORT=fixture` for the API. The call
  is a scripted, labelled conversation with no Daily room, speech provider or key (this is what the Playwright specs use).
- **With real providers:** put `LIVE_INTERVIEW_ENABLED=true`, `LIVE_INTERVIEW_TRANSPORT=daily` (the default; replace
  a `fixture` value left from the step above), `LLM_PROVIDER=openrouter`, `DAILY_API_KEY`, `DEEPGRAM_API_KEY` and
  `OPENROUTER_API_KEY` in `.env` (the agent reports itself unavailable unless the LLM provider is OpenRouter), then
  start the agent with the `live` Compose profile. `LLM_PROVIDER` in the root `.env` applies to the whole stack: the
  API and worker then send CV extraction, grading and every other LLM call to OpenRouter too, so do this only on an
  isolated trial stack with synthetic data (see [Live AI](#live-ai)):

  ```bash
  docker compose --profile live up -d --build
  ```

Then, as any expert, *Interviews* → *FP&A live conversation* → setup check (microphone, optional camera preview that is
never sent) → call with the AI interviewer, captions and a server-anchored timer. Ops review the transcript, the
per-question analysis and score cards under *Ops → Interviews*; a person decides. The camera is never sent, analysed
or recorded. Configuration, architecture, rollback, data handling and the real-provider test reports are in
[docs/live-interviews.md](docs/live-interviews.md).

### Demo on a database that has already been used

The seed describes a fresh database. On the shared demo machine some synthetic records were changed during QA on
6 December: Daniel's five-hour Atlas offer is already accepted (he shows 20 h committed, no pending offer), his own
capacity review was closed (Dr Priya Raman's seeded review remains), an unpublished synthetic assessment draft and an
"FP&A Budget Variance Commentary Review" AI draft exist, a simulated task-platform import has run, and
`aptura.qa.20261206@example.com` is a registered expert whose profile is still unconfirmed. To show the extra-hours
offer again, show the new-expert journey with a fresh synthetic account, or start from a clean seed, ask before
resetting that database. For a new expert, register any `@example.com` address and upload
`backend/seed/samples/cvs/alex-morgan-cv.pdf`; decimal hourly rates (45.50) confirm normally now.

## Tests

```bash
(cd backend && .venv/bin/python -m pytest -q)     # API journey + rules against real Postgres (uses expert_sourcing_test DB)
(cd backend && .venv/bin/alembic check)           # models match the migrations (against a migrated database)
(cd apps/web && npm run lint)                     # typegen + tsc (no ESLint rules are configured)
(cd apps/web && npm run build)                    # production build
(cd apps/web && npx playwright install chromium && npx playwright test)   # browser journeys; needs a freshly seeded running stack
(cd backend && .venv/bin/python -m evals.cv_extraction)   # CV extraction eval (see below); add --holdout for unseen CVs
```

The live-agent turn-taking tests (`tests/test_live_pipeline.py`) skip unless `requirements-live.txt` is installed. The
two live-interview Playwright specs skip unless the API runs with `LIVE_INTERVIEW_ENABLED=true` and
`LIVE_INTERVIEW_TRANSPORT=fixture`. Use a fresh database for each full Playwright run: several specs change shared demo
data.

Live checks against the configured model. Each one drops and rebuilds the schema of a throwaway database whose name
must end in `_live_check`; it does not create that database, so create it once first (for example
`docker compose exec db createdb -U app aptura_live_check`). Run them from `backend/`, which reads `backend/.env`, not
the root `.env`. Give the provider settings to each check command only (as below, or in `backend/.env`), not as shell
exports: an exported `LLM_PROVIDER` or key would also override `.env` for any `docker compose` command run later from
that shell, including the provider cutover below.

```bash
cd backend
PGPORT=5432   # the Compose database's host port: use POSTGRES_HOST_PORT from the root .env if you set it
read -rs OR_KEY   # paste the OpenRouter key; it stays in this shell variable and is not exported
LLM_PROVIDER=openrouter OPENROUTER_API_KEY="$OR_KEY" \
  LIVE_CHECK_DATABASE_URL=postgresql+psycopg://app:app@localhost:$PGPORT/aptura_live_check .venv/bin/python -m evals.live_capabilities
LLM_PROVIDER=openrouter OPENROUTER_API_KEY="$OR_KEY" \
  LIVE_CHECK_DATABASE_URL=postgresql+psycopg://app:app@localhost:$PGPORT/aptura_live_check .venv/bin/python -m evals.restricted_assistant
unset OR_KEY
```

Without a provider setting the run uses fixture mode. To check Bedrock instead, give `LLM_PROVIDER=bedrock` (and
`AWS_REGION` plus credentials from the default chain) in place of the two OpenRouter settings, or drop the prefixes
and rely on `backend/.env`.

Check the printed `Provider:` line before relying on a result: in fixture mode the harness passes without calling a
model. `live_capabilities` calls seven capabilities once each (CV parsing, assessment generation, grading, the
assistant with a prompt-injection probe, interview evaluation, integrity follow-ups and the compliance assistant); it
does not cover the live interviewer or the restricted assistant. `restricted_assistant` measures false refusals,
missed refusals and leakage in independent-work mode. Results: [docs/evals](docs/evals/README.md).

- **API tests** cover the full journey, RBAC, CSRF, attempt limits and auto-reject, duplicate applications, version-scoped carry-over,
  capacity, removal keeping history, duplicate-account signals, assignment-time eligibility (mandatory skills, unknown vs
  insufficient experience, admin-only audited overrides), expired qualifications and retakes, terms acceptance, full-quote
  evidence checks, stale-embedding exclusion, and the OpenRouter client (mocked HTTP: strict schema, retries, timeouts,
  error mapping, usage, no key leakage) and configuration validation.
- **Playwright** runs a new expert and ops in separate browser contexts from registration to assignment, the admin
  eligibility-override flow, new-expert profile confirmation with field errors and a decimal rate
  (`e2e/profile-confirmation.spec.ts`), four-eyes approval in the browser (`e2e/four-eyes.spec.ts`), and one integrated
  final-product scenario (`e2e/final-product.spec.ts`: availability, staffing
  offer, Project Hub, assistant with citations and human fallback, simulated earnings, an availability review, sourcing
  links and interviews). Later specs cover the connected expert and ops experience (`connected.spec.ts`),
  project-scoped ops, switching, Team access and the expert opportunity card (`project-scope.spec.ts`), per-task
  projects (`task-based.spec.ts`), the live interview call layout, captions and ops review with the fixture transport
  (`live-interview.spec.ts`, `live-mic.spec.ts`), and regressions from review rounds (`regressions.spec.ts`,
  `review-round*.spec.ts`) and from the final release audit (`release-audit.spec.ts`).
- **Last full run** (release audit, 8 December 2026, fresh seed): backend 445 passed and 1 skipped (the live pipeline
  file, which passes with `requirements-live.txt` installed), Playwright 52 of 52. Details and what was not run:
  [docs/FINAL_HANDOVER.md](docs/FINAL_HANDOVER.md#test-results).
- **Final-product API tests** cover the operational week and DST, carry-forward of commitments only, reductions to review,
  double-allocation under concurrent offers, scheduler idempotency, visibility and invite-only access, links that never
  grant access, attribution, Project Hub audiences, assistant restricted mode and prompt-injection handling, four-eyes
  approvals, rate snapshots, currencies kept apart, mock-provider idempotency, and interview evaluation (text only,
  unverified evidence dropped, simulated transcripts skipped).
- **Refinement tests** (`test_invariants.py`, `test_compliance_integrity.py`) cover the four assessment invariants
  (see [docs/INVARIANTS.md](docs/INVARIANTS.md)), required declarations, permitted tools, sensitive-data blocking with
  input preserved, project policies that try to weaken platform rules, onboarding and staffing checks, duplicate files,
  the fixture detector, similarity, the form schema (no code or expressions), the proposal flow and open limit, role
  qualification, assistant restrictions across sessions, the ops assistant, and fixed, on-acceptance and unverified-hours
  payments.
- **Later API tests** cover the connected experience (application workspace, interview library versions, restricted
  assistant), project scope (`test_project_scope.py` and the `test_pr6_round*.py` regressions: assignments, revokes,
  notification audiences, rollback preparation), the compliance workspace, staffing interest
  (`test_staffing_interest.py`), per-task projects (`test_task_based.py`), ranking presets and filters
  (`test_ranking.py`), live interviews (`test_live_interviews.py`, `test_live_interview_api.py`: rooms, deadlines,
  transcripts, technical endings) and the per-question interview analysis (`test_interview_analysis.py`).

**Latest results.** Backend `pytest` on main after PR #7 plus this README update (8 December 2026, cloud sandbox, fixture AI): 441 passed,
1 skipped (the live-agent pipeline tests, which need `requirements-live.txt`). Playwright was last run in full for
PR #6 (20 of 20 on a freshly seeded database, including the two live-interview specs with the fixture transport); PR #7
reran `live-interview.spec.ts` (2 of 2). The PR #4 QA findings, their root causes and the retests are in
[docs/QA_REMEDIATION.md](docs/QA_REMEDIATION.md).
- **Extraction eval** scores the configured LLM against hand-labelled gold for 17 synthetic CVs: skill precision/recall/F1,
  domain precision/recall, years, evidence-support rate, structured-output validity, latency, tokens, reported cost, and
  failure examples. In fixture mode it only checks the harness (1.0 by construction). Latest live run (Haiku 5.5 via
  OpenRouter, prompt cv-v3): skill F1 0.98, domain recall 0.91, years exact 1.0, evidence support 1.0, 17/17 valid,
  p50 6.4 s, about $0.001 per CV. Full results and failure cases: [docs/evals](docs/evals/README.md).

## Live AI

Default is fixture mode: no network, and every AI-derived item is labelled *Demo AI (fixture)*. The LLM and the
embedding model are configured separately (`LLM_PROVIDER`, `EMBEDDING_PROVIDER`: `fixture`, `openrouter` or `bedrock`);
see [ADR 0002](docs/adr/0002-ai-providers-and-embedding-spaces.md) and `.env.example`.

**OpenRouter (live trial).** Put the key in `.env` (git-ignored), never in code or chat:

```bash
LLM_PROVIDER=openrouter
OPENROUTER_API_KEY=sk-or-...
# optional: EMBEDDING_PROVIDER=openrouter  (then run the re-embed command below)
```

Defaults: `anthropic/claude-haiku-5.5` for extraction and grading (strict JSON-schema structured output) and
`amazon/titan-embed-text-v2` (1024-d) for embeddings, both checked against OpenRouter's model lists on 2026-12-06.
Calls have bounded timeouts and retries, no fallback to another provider, and record tokens, cost and latency.

**Per-capability models.** Every AI capability has its own model setting (default Claude Haiku 5.5); leave them blank
to use the default: `CV_PARSER_MODEL`, `GRADING_MODEL`, `ASSESSMENT_GENERATION_MODEL`, `ASSISTANT_MODEL`,
`ASSISTANT_RESTRICTED_MODEL`, `ASSISTANT_GUARD_MODEL`, `INTERVIEW_EVALUATION_MODEL`, `INTERVIEW_FOLLOWUP_MODEL`,
`INTERVIEW_DRAFT_MODEL`, `INTEGRITY_FOLLOWUPS_MODEL`, `COMPLIANCE_ASSISTANT_MODEL`, `JOB_DESCRIPTION_DRAFT_MODEL`
and `LIVE_INTERVIEW_MODEL` (used by the live agent).

**Upgrading an existing Compose deployment to this release:** Compose used to drop `ASSESSMENT_GENERATION_MODEL`,
`ASSISTANT_MODEL`, `INTERVIEW_EVALUATION_MODEL`, `INTEGRITY_FOLLOWUPS_MODEL` and `COMPLIANCE_ASSISTANT_MODEL`; it
now passes them to the containers. Before recreating the containers, check those five in `.env` against the
configured provider (blank in fixture mode, a `vendor/model` id for OpenRouter, a Bedrock id for Bedrock), the same
check as in the provider cutover below; a value the provider rejects now stops the API and worker from starting.
Check the values Compose will actually use, not only `.env`, even when the provider stays the same: a shell export
overrides `.env`. `env | grep -E '^(AI_PROVIDER|LLM_PROVIDER|EMBEDDING_PROVIDER|[A-Z_]*_MODEL)='` must print
nothing, and `docker compose config api worker | grep -E 'PROVIDER|_MODEL'` shows the effective provider and model
values together, from the same inputs the recreation will use. If a replacement fails to start, correct
the inputs and recreate the services; restarting with the same environment does not help. Startup only checks that
an id fits the provider, not that the provider can serve it, and the health check makes no model call: before
serving traffic, run the live capability check below (or use each changed capability once) after setting one of
these five for the first time. That check reads `backend/.env`, not the root `.env`, so give it the same five model
values that `docker compose config` printed (as command prefixes, like the provider settings); otherwise it tests
the default model while the containers use another.

**Bedrock (AWS production).** `LLM_PROVIDER=bedrock`, `EMBEDDING_PROVIDER=bedrock`, `AWS_REGION`, and credentials from
the default chain (a task role in ECS). Defaults: `eu.anthropic.claude-haiku-5-5` and `amazon.titan-embed-text-v2:0`.
Not smoke-tested from the build environment (no AWS account there).

**Changing the embedding provider or model** starts a new similarity space; vectors from different models are never
compared. Recreate the services so they load the new `.env` (a restart alone keeps the old environment), then
fill the new space:

```bash
docker compose up -d --force-recreate api worker
docker compose run --rm api python -m app.tools.reembed     # queues every profile and project; the worker embeds them
```

Until then, ranking leaves semantic similarity out (the matches screen says so) rather than mixing spaces.
Every worker that reads the queue must run this version (or later) before you queue a re-embed: older workers ignore
the event's target space. A worker configured for another space hands the event back without using an attempt;
if an incompatible worker receives it again more than 24 hours after its first hand-back, it is marked failed with
"No compatible worker" in its error (the check runs on that delivery, not on a timer).

**Switching away from OpenRouter** (for example to Bedrock before handling real CVs): only re-embed events name a
target space; ordinary CV confirmations and project changes do not, so any worker still running with the OpenRouter
configuration will send them to OpenRouter. Each process reads its settings and builds its OpenRouter client once at
start, so editing `.env` (or removing `OPENROUTER_API_KEY`) does not change a running worker. Stop intake and the old
workers first, check that none is left, then start under the new configuration:

```bash
docker compose stop api worker live-agent       # no new intake; no old worker reads the queue or claims live rooms
docker compose ps --all api worker live-agent   # every one of them must show as exited (or absent) before you continue
# edit the root .env: LLM_PROVIDER / EMBEDDING_PROVIDER, remove OPENROUTER_API_KEY, and clear or translate every
# *_MODEL override that holds an OpenRouter id (vendor/model): Bedrock rejects them and the API would not start.
# Going back to fixture mode instead? Clear every *_MODEL override: fixture mode refuses any explicit model id.
env | grep -oE '^(AI_PROVIDER|LLM_PROVIDER|EMBEDDING_PROVIDER|OPENROUTER_API_KEY|[A-Z_]*_MODEL)='   # names only; must print nothing (shell exports override .env)
docker compose config api worker | grep -E 'PROVIDER|OPENROUTER_API_KEY|_MODEL' \
  | sed -E 's/(OPENROUTER_API_KEY: *)[^" ].*/\1<set: remove it>/'   # what Compose will start with, key value hidden
docker compose up -d --force-recreate api worker
docker compose exec api python -c "from app.core.config import get_settings as g; s=g(); print(s.resolved_llm_provider, s.resolved_embedding_provider)"
                                        # confirm the new providers before reopening intake
```

Run these from the repository root, where `docker-compose.yml` and the root `.env` are; `docker compose config`
shows exactly what the new containers will receive, whatever shell or directory the values came from.
`--force-recreate` on its own is not enough: Compose recreates `api` first and only replaces `worker` once the new
`api` is healthy, so the old worker would overlap with the new intake. If a cutover is interrupted, repeat it from the
`stop` step. Live interviews run only through OpenRouter, so leave the `live` profile stopped after moving to
Bedrock (set `LIVE_INTERVIEW_ENABLED=false`). On a multi-replica deployment, scale old workers to zero and confirm none is running before the new API
takes traffic. Revoking the key in the OpenRouter dashboard is the definitive stop for any consumer you cannot verify.

**Running the extraction eval live** (first check that OpenRouter can route the request as configured):

```bash
docker compose run --rm -e LLM_PROVIDER=openrouter api python -m app.tools.check_openrouter
docker compose run --rm -e LLM_PROVIDER=openrouter api python -m evals.cv_extraction
```

OpenRouter is refused unless `ENVIRONMENT` is listed in `OPENROUTER_ALLOWED_ENVIRONMENTS` (default `local,trial`):
it sends CV text to a third party, so use it only on an isolated trial deployment with synthetic CVs. The gate is a
deployment policy, not a content check: the app cannot tell a real CV from a synthetic one, so adding an environment
to the allowlist means accepting that any CV uploaded there goes to OpenRouter. Production should use Bedrock.

AI grades are suggestions; a person makes the decision when the rubric or the assessment says so.

## Project layout

```
backend/            FastAPI modular monolith (app/modules/<domain>), Alembic, worker, seed, evals, tests
backend/live_agent/ Pipecat live-interview agent (image Dockerfile.live, Compose profile `live`)
apps/web/           Next.js app: public job board, /expert portal, /ops back-office; Playwright e2e
docs/               architecture.md (full design), ARCHITECTURE_NOTE.md (as built), COMPLIANCE.md, INVARIANTS.md,
                    PROJECT_SCOPE.md, live-interviews.md, QA_REMEDIATION.md, adr/, evals/
infra/              ElasticMQ queue config
docker-compose.yml  Postgres+pgvector, MinIO, ElasticMQ, api, worker, web, live-agent (profile `live`)
```

## What's cut and known limitations

- **Not built:** PM workspace, reviewer dashboards, time tracking inside the platform, a real task-platform integration (the
  provider is simulated and labelled), transcription of recorded async audio answers (they are human-reviewed only;
  only live interviews are transcribed, by Deepgram), automated retention and
  subject-access export, and LinkedIn, Ashby or agency integrations (links and attribution only). See
  [docs/COMPLIANCE.md](docs/COMPLIANCE.md) for the compliance gaps. Payments are recorded, never executed, and no bank
  details are stored.
- **Integrations are boundaries only.** Ashby (recruiting sync), Deel (onboarding) and Pangram (AI-content detection)
  have disabled adapters and documented contracts; nothing calls them. Similarity is word-overlap only, so paraphrase is
  not caught. Category quotas are enforced per form (the open-proposal limit counts across forms); sections inside assessments are not multi-step yet.
- **Live AI interviews are experimental** and off by default: verified on a developer PC with real providers and
  synthetic interviews only, not approved for real candidates. Limits are listed in
  [docs/live-interviews.md](docs/live-interviews.md).
- **Identity checks are manual** (ops views the document); no KYC provider. E-signature is a typed-name signature with consent,
  version and hash recorded, not a qualified e-signature provider.
- **Email/SES is not wired**; notifications are in-app (bell) only.
- **Bedrock path** is implemented but was not smoke-tested from the build sandbox (no AWS credentials there). The S3 and SQS adapters
  were tested against an AWS API emulator; the Compose file uses MinIO and ElasticMQ.
- **Attempt limits are per assessment version for life.** When an expert has used them all (for example to retake an
  expired project-test pass), ops can grant one more attempt with a written reason from that attempt's page (open it from the expert's page,
  *Assessments*; this works for an expired pass as well as a failed attempt); the grant is
  audited, and steps and applications closed only for lack of attempts reopen. Existing memberships and applications
  stay linked to the version they were created with, so publishing a new version does not re-point them.
- **No infrastructure-as-code** yet; the AWS mapping is in the architecture note.
- Cross-portal updates use short polling (4–5 s) rather than websockets.
- Audit timestamps in seed data are all "today", since the seed runs through the live API.
