# Aptura expert sourcing platform

One backend, two front doors: an **expert portal** (browse jobs, apply with a CV, take assessments, onboard, see projects)
and an **ops back-office** (publish jobs, review applicants and assessments, onboard, rank and staff experts, keep each
expert's full history). Built for the two-day work trial; the full design is in [docs/architecture.md](docs/architecture.md)
and the as-built summary is in [docs/ARCHITECTURE_NOTE.md](docs/ARCHITECTURE_NOTE.md). Decisions are recorded in [docs/adr](docs/adr).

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
| Ops (also admin: can override eligibility blockers with a reason) | `ops@aptura.dev` / `demo1234` |
| Expert (fully onboarded, with history) | `maya.chen@example.com` / `demo1234` |
| Any other seeded expert | `<first>.<last>@example.com` / `demo1234` (e.g. `tom.becker@example.com`) |
| API docs | http://localhost:8000/docs |
| MinIO console | http://localhost:9001 (`minioadmin` / `minioadmin`) |

Sample CVs for the live demo are in [`backend/seed/samples/cvs/`](backend/seed/samples/cvs):
`alex-morgan-cv.pdf` and `elena-petrova-cv.docx` parse into full profiles with analysis;
`unknown-cv.pdf` has no fixture, so it shows the honest fallback (keyword matches only, no invented analysis).

Reset the demo data (database, uploaded files and queue). Stop the app first so nothing is in flight:

```bash
docker compose stop web worker api
docker compose run --rm api python -m seed --reset
docker compose up -d
```

If a reset fails partway, keep the API stopped and run it again until it succeeds: uploaded files may already be gone
while database rows still point at them. The Compose entrypoint refuses to serve a half-reset demo, but a direct
`uvicorn` launch does not check.

If a reset stops with an error, keep the app stopped and run it again: until a reset completes, the API refuses to start
on the half-reset data.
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

Other seeded states to show: a written clinical answer waiting for manual grading (*Assessment reviews*), an expert auto-rejected
after using both quiz attempts, an offer not yet accepted, an ID awaiting verification, an unsigned MSA, an unconfirmed profile.

## Tests

```bash
(cd backend && .venv/bin/pytest -q)               # API journey + rules against real Postgres (uses expert_sourcing_test DB)
(cd apps/web && npx playwright install chromium && npx playwright test)   # two-role browser journey; needs a freshly seeded running stack
(cd backend && .venv/bin/python -m evals.cv_extraction)   # CV extraction eval (see below)
```

- **API tests** cover the full journey, RBAC, CSRF, attempt limits and auto-reject, duplicate applications, version-scoped carry-over,
  capacity, removal keeping history, duplicate-account signals, assignment-time eligibility (mandatory skills, unknown vs
  insufficient experience, admin-only audited overrides), expired qualifications and retakes, terms acceptance, full-quote
  evidence checks, stale-embedding exclusion, and the OpenRouter client (mocked HTTP: strict schema, retries, timeouts,
  error mapping, usage, no key leakage) and configuration validation.
- **Playwright** runs a new expert and ops in separate browser contexts from registration to assignment, plus the admin
  eligibility-override flow.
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
docker compose stop api worker          # no new work is accepted and no old worker consumes the queue
docker compose ps --all api worker      # every api and worker container must show as exited before you continue
# edit .env: LLM_PROVIDER / EMBEDDING_PROVIDER, remove OPENROUTER_API_KEY
docker compose up -d --force-recreate api worker
```

`--force-recreate` on its own is not enough: Compose recreates `api` first and only replaces `worker` once the new
`api` is healthy, so the old worker would overlap with the new intake. If a cutover is interrupted, repeat it from the
`stop` step. On a multi-replica deployment, scale old workers to zero and confirm none is running before the new API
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
apps/web/           Next.js app: public job board, /expert portal, /ops back-office; Playwright e2e
docs/               architecture.md (full design), ARCHITECTURE_NOTE.md (as built)
infra/              ElasticMQ queue config
docker-compose.yml  Postgres+pgvector, MinIO, ElasticMQ, api, worker, web
```

## What's cut and known limitations

- **Not built yet (ordered backlog, one PR each):** AI interviewer and page-aware support assistant (PR 3), weekly availability and
  staffing requests (PR 4), task-platform integration through a mocked provider (PR 5), then CV refresh and payment policies.
  PM workspace, reviewer dashboards, time tracking and payouts are out of the trial scope. None of these are shown in the UI.
- **Identity checks are manual** (ops views the document); no KYC provider. E-signature is a typed-name signature with consent,
  version and hash recorded, not a qualified e-signature provider.
- **Email/SES is not wired**; notifications are in-app (bell) only.
- **Bedrock path** is implemented but was not smoke-tested from the build sandbox (no AWS credentials there). The S3 and SQS adapters
  were tested against an AWS API emulator; the Compose file uses MinIO and ElasticMQ.
- **An expired project-test pass can only be retaken while attempts remain** on that assessment version (attempt limits
  are per version for life). Existing memberships and applications stay linked to the version they were created with,
  so publishing a new version does not help them: there is no ops action yet to reset attempts or re-point an existing
  step. The only route today is a new project or job that uses the new version (an expert can't be invited twice to the
  same project or apply twice to the same job). Planned: an audited ops action to grant one more attempt.
- **No infrastructure-as-code** yet; the AWS mapping is in the architecture note.
- Cross-portal updates use short polling (4–5 s) rather than websockets.
- Audit timestamps in seed data are all "today", since the seed runs through the live API.
