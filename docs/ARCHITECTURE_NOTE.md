# Architecture note (as built)

The full design, including the parts not built in two days, is in [architecture.md](architecture.md). This note describes what
the repository actually contains.

## Shape

A **modular monolith**: one FastAPI service whose domains live in `backend/app/modules/<domain>` and talk through service
functions, one background worker sharing the same code, one Next.js app serving both portals, one Postgres database.
For a two-day build with one team this keeps transactions simple (an application, its requirements, the audit event and the
outbox message commit together) while the module boundaries make later extraction possible.

```mermaid
flowchart LR
  subgraph Browser
    E[Expert portal /expert]
    O[Ops back-office /ops]
    G[Public job board]
  end
  E & O & G -->|same-origin /api/*| W[Next.js web]
  W -->|rewrite| A[FastAPI API]
  A --> PG[(Postgres 16<br/>pgvector + full-text)]
  A --> S3[(Object storage<br/>CVs, ID documents)]
  A -->|outbox row, same transaction| PG
  D[Dispatcher] -->|publish| Q[[Queue + DLQ]]
  PG --> D
  Q --> K[Worker]
  K --> AI[AI provider<br/>fixture or Bedrock]
  K --> PG
  K --> S3
```

**Background work** (CV parsing, embeddings, written-answer grading, project re-indexing) always starts with a row in
`outbox_events`, written in the same transaction as the change that caused it. The worker either claims rows directly
(`QUEUE_BACKEND=db`, `FOR UPDATE SKIP LOCKED`) or a dispatcher publishes them to SQS and a consumer processes them
(`QUEUE_BACKEND=sqs`). Each event's effects and its `processed_events` marker commit together, so redelivery is harmless. A handler takes a lease on its event when it starts (status `running`), and only the delivery holding the current lease can record a failure. If a handler has not finished after 30 minutes its worker is presumed lost and an attempt is charged, so a job that keeps killing its worker still ends as failed after five tries. An event that was dispatched but never picked up (a lost message or queue outage) is re-queued without using an attempt. Recovery can occasionally run a handler twice, which costs a duplicate AI call but never a duplicate commit, and a handler whose lease was taken back discards its result instead of overriding a later decision. Worker upgrades and rollbacks are stop-the-world: stop every worker of the old version before starting the new one, so old and new consumers never handle the same event. Rolling back to a version without the `running` state needs two steps in between, with every worker stopped: purge the SQS queue and keep every dispatcher and consumer stopped for a full 60 seconds after the purge request succeeds (SQS can still deliver old messages, and delete new ones, while a purge is in progress), so no earlier delivery can race the republished one in the older worker, whose failure path does not check the processed marker; then run `UPDATE outbox_events SET status = 'pending' WHERE status IN ('dispatched', 'running')`, since older workers only pick up `pending` rows.
After 5 failed attempts the event is dead-lettered and the domain object (the CV or the attempt) is marked failed, which shows
on the ops dashboard with a retry button.

## AWS mapping

| Local (Compose) | AWS |
|---|---|
| `web` container | ECS Fargate service behind an ALB (or Amplify Hosting) |
| `api` container | ECS Fargate service behind the same ALB, `/api/*` path rule |
| `worker` container | ECS Fargate service, scaled on SQS queue depth |
| Postgres + pgvector | RDS for PostgreSQL 16 with the `vector` extension, Multi-AZ |
| MinIO | S3 bucket with SSE, Block Public Access, presigned or proxied downloads |
| ElasticMQ | SQS standard queue + DLQ (redrive after 5 receives) |
| Fixture AI | Bedrock: Claude Haiku 5.5 (EU inference profile) for parsing and grading, Titan Embeddings V2 |
| Server-side sessions | Same, or Cognito for SSO/MFA later |
| In-app notifications | + SES for email |
| `.env` | Secrets Manager / SSM Parameter Store, task IAM roles instead of keys |
| Logs | CloudWatch Logs; EventBridge Scheduler for periodic jobs (offer expiry, profile refresh) |

## Data model (34 tables)

```mermaid
erDiagram
  USER ||--o| EXPERT_PROFILE : "has"
  EXPERT_PROFILE ||--o{ EXPERT_SKILL : ""
  EXPERT_PROFILE ||--o{ EXPERT_DOCUMENT : "CV, ID"
  EXPERT_DOCUMENT ||--o{ CV_EXTRACTION : "immutable per run"
  EXPERT_PROFILE ||--o{ APPLICATION : ""
  JOB ||--o{ APPLICATION : ""
  JOB }o--o| PROJECT : "project jobs only"
  JOB ||--o{ JOB_ASSESSMENT : "steps"
  ASSESSMENT_DEFINITION ||--o{ ASSESSMENT_VERSION : "immutable"
  APPLICATION ||--o{ ASSESSMENT_REQUIREMENT : ""
  PROJECT_MEMBERSHIP ||--o{ ASSESSMENT_REQUIREMENT : ""
  ASSESSMENT_VERSION ||--o{ ASSESSMENT_ATTEMPT : ""
  EXPERT_PROFILE ||--o{ ASSESSMENT_ATTEMPT : ""
  EXPERT_PROFILE ||--o{ OFFER : ""
  EXPERT_PROFILE ||--o{ IDENTITY_VERIFICATION : ""
  CONTRACT_TEMPLATE ||--o{ SIGNED_CONTRACT : "version + sha256"
  PROJECT ||--o{ PROJECT_MEMBERSHIP : ""
  PROJECT_MEMBERSHIP ||--o{ ENGAGEMENT_TERMS : "versioned"
  EXPERT_PROFILE ||--o{ PROJECT_MEMBERSHIP : ""
  TALENT_POOL ||--o{ POOL_MEMBERSHIP : ""
  EXPERT_PROFILE ||--o{ AUDIT_EVENT : "timeline"
```

Key decisions:

- **The expert is the centre**, not the application. Profile, skills with evidence, documents, attempts, onboarding and memberships
  all hang off `expert_profiles`, so a second application reuses everything.
- **Separate state machines** for job, application, attempt, offer, identity and membership (`core/state.py`). Illegal transitions
  raise; assignment returns **409 with `blocked_by`** listing every unmet condition.
- **Assessment versions are immutable.** A pass carries over only for the same version and while `valid_until` is in the future.
  Attempt limits are enforced under a row lock on the expert.
- **Removal never deletes.** Memberships end with `removed`/`completed`, a reason, and a rating that feeds matching.
- **Audit events** record actor, from/to state and reason for every consequential action; they drive the expert timeline.
- **Integrity signals** (same CV hash, same ID hash, similar email, same phone) are raised for review, never auto-actioned.

## Talent intelligence

- **Extraction**: CV text → strict tool schema → Pydantic. Each skill and domain carries a verbatim evidence quote, which is checked
  against the CV; unsupported items are dropped. Unknown CVs in fixture mode fall back to keyword matching and say so.
- **Search**: Postgres full-text (`tsvector` + GIN) over the confirmed profile, plus structured filters (skills, domain, assessment
  score, past project, pool, readiness).
- **Ranking** (`intelligence/matching.py`, policy `match-v1`) is deterministic and explainable:
  `fit = Σ(weight × score) / Σ(weights of known features)`, `coverage = Σ(known weights) / Σ(all weights)`.
  Weights: skills 35, domain 25, relevant assessments 20, experience 15, past performance 5. Missing data lowers coverage instead of
  counting as zero, and is shown. Mandatory skills and minimum years decide eligibility, not score. The snapshot is saved with each invitation.
- **Embeddings** (Titan V2, or a labelled lexical hash in fixture mode) are stored per profile version for semantic retrieval; the
  ranking itself does not depend on them, so it stays reproducible.

## Security

Argon2 password hashes; random session tokens stored hashed; HTTP-only SameSite cookies; a custom-header CSRF check on mutations;
role checks on every ops route and ownership checks on every expert route; ID documents downloadable by ops only; file type sniffed
from magic bytes with a size cap; answer keys and rubric guidance never sent to candidates.

## Known limits

- **Stale SQS dispatches.** The sweep cannot tell a lost SQS message from one still queued behind a long backlog, so after
  30 minutes it makes the event publishable again. The lease and processed marker stop double effects, but under sustained
  backlog the duplicates cost queue capacity. Before production: alarm on queue age well under 30 minutes, and scale
  consumers on it.
- **Demo reset scope.** Reset only runs against an empty or seed-marked database and only against local MinIO/ElasticMQ
  hosts (or local file storage), but it empties the whole configured directory, bucket and queues. Give each local
  deployment its own storage directory, bucket and queues; they are not shared safely. An interrupted reset must be rerun
  before the API serves again; only the Compose entrypoint enforces that.
- **Interrupted lease before the handler.** A worker killed (or whose release fails) between taking a lease and starting
  the handler leaves the same state as one killed mid-handler, so the 30-minute sweep charges it an attempt. Telling them
  apart would need a commit between the row lock and the handler, which the lock-through-handler design rules out.

## Next steps

1. Weekly availability prompts and capacity-aware staffing (design §11), then the PM workspace with scoped grants (§4).
2. CDK stack for the AWS mapping above, with CI running the API tests, Playwright and the extraction eval against Bedrock.
3. KYC and e-signature providers behind the existing identity and contract interfaces; SES notifications.
4. Page-aware support assistant and the recorded interview (§9, §10).
5. Learn ranking weights from staffing outcomes once there is enough history, keeping the explanation format.
