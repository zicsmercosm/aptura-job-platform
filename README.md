# Aptura expert sourcing platform

One backend, two front doors: an **expert portal** (browse jobs, apply with a CV, take assessments, onboard, see projects)
and an **ops back-office** (publish jobs, review applicants and assessments, onboard, rank and staff experts, keep each
expert's full history). Built for the two-day work trial; the full design is in [docs/architecture.md](docs/architecture.md)
and the as-built summary is in [docs/ARCHITECTURE_NOTE.md](docs/ARCHITECTURE_NOTE.md).

## Quick start (Docker, no AWS account needed)

```bash
cp .env.example .env          # optional, defaults work offline
docker compose up --build     # first build takes a few minutes
```

Open **http://localhost:3000**. The API container migrates and seeds demo data on first start (safe to repeat).

| | |
|---|---|
| Ops | `ops@aptura.dev` / `demo1234` |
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
  capacity, removal keeping history, and duplicate-account signals.
- **Playwright** runs a new expert and ops in separate browser contexts from registration to assignment.
- **Extraction eval** scores the configured AI provider against hand-labelled gold for 17 synthetic CVs: skill precision/recall/F1,
  domain recall, years, and the share of evidence quotes that really appear in the CV. In fixture mode it only checks the harness
  (1.0 by construction); run it with `AI_PROVIDER=bedrock` to measure the live model.

## Live AI (Amazon Bedrock)

Default is `AI_PROVIDER=fixture`: no network, and every AI-derived item is labelled *Demo AI (fixture)*. To use real models,
set in `.env`:

```bash
AI_PROVIDER=bedrock
AWS_REGION=eu-west-2
# an identity with bedrock:InvokeModel only; MinIO and ElasticMQ use their own local keys
AWS_ACCESS_KEY_ID=...
AWS_SECRET_ACCESS_KEY=...
```

CV parsing and written-answer grading use Claude Haiku 5.5 (`eu.anthropic.claude-haiku-5-5`, EU cross-region profile) through the
Converse API with a strict tool schema; embeddings use Titan Text Embeddings V2 (1024-d). Outputs are validated with Pydantic,
evidence quotes are checked against the CV text, and failures are visible and retryable rather than silently skipped.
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

- **Not built (P1/P2 in the design):** weekly availability prompts, PM workspace and scoped reviewer grants, 90-day profile refresh,
  page-aware AI support assistant, recorded AI interview, time tracking and payouts. They are not shown in the UI.
- **Identity checks are manual** (ops views the document); no KYC provider. E-signature is a typed-name signature with consent,
  version and hash recorded, not a qualified e-signature provider.
- **Email/SES is not wired**; notifications are in-app (bell) only.
- **Bedrock path** is implemented but was not smoke-tested from the build sandbox (no AWS credentials there). The S3 and SQS adapters
  were tested against an AWS API emulator; the Compose file uses MinIO and ElasticMQ.
- **No infrastructure-as-code** yet; the AWS mapping is in the architecture note.
- Cross-portal updates use short polling (4–5 s) rather than websockets.
- Audit timestamps in seed data are all "today", since the seed runs through the live API.
