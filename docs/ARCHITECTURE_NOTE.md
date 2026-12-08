# Architecture note (as built)

The full design, including the parts not built in two days, is in [architecture.md](architecture.md). This note describes what
the repository actually contains. Decision records: [ADR 0001](adr/0001-keep-nextjs-as-presentation-layer.md) (Next.js stays,
as presentation only), [ADR 0002](adr/0002-ai-providers-and-embedding-spaces.md) (AI providers and embedding spaces),
[ADR 0003](adr/0003-operational-week-and-capacity-ledger.md) (operational week and capacity ledger),
[ADR 0004](adr/0004-read-only-support-assistant.md) (read-only support assistant),
[ADR 0005](adr/0005-earnings-and-mock-task-platform.md) (earnings and the mock task platform) and
[ADR 0006](adr/0006-reduced-scope-async-interviewer.md) (reduced-scope interviewer),
[ADR 0007](adr/0007-shared-compliance-policy-and-integrity.md) (shared compliance policy and integrity),
[ADR 0008](adr/0008-proposals-separate-from-qualification.md) (proposals separate from qualification),
[ADR 0009](adr/0009-restricted-assistant-mode.md) (restricted assistant mode),
[ADR 0010](adr/0010-versioned-interview-library.md) (versioned interview library) and
[ADR 0011](adr/0011-project-scoped-operations.md) (project-scoped operations). Compliance controls:
[COMPLIANCE.md](COMPLIANCE.md). Live AI interviews (experimental): [live-interviews.md](live-interviews.md). Release
audit, feature matrix and production-readiness requirements: [FINAL_HANDOVER.md](FINAL_HANDOVER.md).

## Shape

A **modular monolith**: one FastAPI service whose domains live in `backend/app/modules/<domain>` and talk through service
functions, one background worker sharing the same code, one Next.js app serving both portals, one Postgres database.
Next.js is presentation only (routing, layouts, themes, UI state, API calls): it has no server actions, no route
handlers and no database access, and its `/api/*` rewrite to FastAPI is a plain same-origin proxy. Every rule lives in FastAPI.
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
  K --> AI[LLM provider<br/>fixture, OpenRouter or Bedrock]
  K --> EM[Embedding provider<br/>configured separately]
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
| Fixture AI / OpenRouter (trial) | Bedrock: Claude Haiku 5.5 (EU inference profile) for parsing and grading, Titan Embeddings V2 |
| Server-side sessions | Same, or Cognito for SSO/MFA later |
| In-app notifications | + SES for email |
| `.env` | Secrets Manager / SSM Parameter Store, task IAM roles instead of keys |
| Logs | CloudWatch Logs; EventBridge Scheduler for periodic jobs (offer expiry, profile refresh) |

## Data model (79 tables)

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
- **Assignment re-checks everything at the moment of assignment**, against current data rather than the state at invite
  time: project open, current terms version accepted (checked on the terms, not inferred from status), every project test
  still backed by a passed attempt that hasn't expired, mandatory skills and minimum years on the current confirmed
  profile (`intelligence/eligibility.py`, shared with ranking), onboarding readiness and capacity (under a project row lock).
  Eligibility has three outcomes: `eligible`, `unknown` (e.g. years of experience not recorded) and `ineligible`; unknown
  is never treated as eligible. Only eligibility blockers are overridable, only by an admin, only with a reason of 10+
  characters and an explicit list of the blocker codes being accepted (so an override can't silently cover a blocker
  that appeared later). The override is stored on the membership (`eligibility_override`) and as an audit event.
  An expired project-test pass reopens the step so the expert can retake it.
- **Assessment versions are immutable.** A pass carries over only for the same version and while `valid_until` is in the future.
  Attempt limits are enforced under a row lock on the expert.
- **Removal never deletes.** Memberships end with `removed`/`completed`, a reason, and a rating that feeds matching.
- **Audit events** record actor, from/to state and reason for every consequential action; they drive the expert timeline.
- **Integrity signals** (same CV hash, same ID hash, similar email, same phone) are raised for review, never auto-actioned.

## Talent intelligence

- **Extraction**: CV text → strict JSON schema (OpenRouter `response_format`, or a Bedrock tool schema) → Pydantic. Each skill and
  domain carries a verbatim evidence quote; the whole normalised quote must appear in the normalised CV text (a matching prefix
  is not enough), otherwise the item is dropped. Unknown CVs in fixture mode fall back to keyword matching and say so.
- **Providers**: the LLM and the embedder are separate interfaces (`integrations/ai`), each `fixture`, `openrouter` or `bedrock`,
  with bounded timeouts and retries, typed errors and no cross-provider fallback. Usage (tokens, cost, latency, upstream host)
  is stored with each extraction and graded answer.
- **Search**: Postgres full-text (`tsvector` + GIN) over the confirmed profile, plus structured filters (skills, domain, assessment
  score, past project, pool, readiness).
- **Ranking** (`intelligence/matching.py`, policy `match-v3`) is deterministic and explainable:
  `fit = Σ(weight × score) / Σ(weights of known features)`, `coverage = Σ(known weights) / Σ(all weights)`.
  Weights: skills 35, domain 25, relevant assessments 20, experience 15, past performance 5. Missing data lowers coverage instead of
  counting as zero, and is shown. Mandatory skills and minimum years decide eligibility (eligible, unknown, ineligible, sorted in
  that order), not score. The snapshot is saved with each invitation.
  Ops pick a preset (Balanced, Skills first, Quality first, Experience first) or custom 0–100 weights, filter (eligibility,
  readiness, fit, coverage, skills, spare hours, confirmed availability, qualifications, evidence), sort, page and compare
  2–4 experts; weights never change the guards ([PROJECT_SCOPE.md](PROJECT_SCOPE.md#ranking-policy-match-v3)).
- **Embeddings** are stored per embedding space (`provider:model:dimensions`; fixture uses its own lexical space). Semantic
  similarity feeds the domain feature only when both vectors are current: same space as the configured embedder, project vector
  computed from the current project text (`projects.embedding_content_hash`), expert vector from the current profile version and
  content. Otherwise it is left out and the matches screen says so. `python -m app.tools.reembed` fills a new space.

## Final-product modules

Added in the final PR, each as its own module under `backend/app/modules` with an additive migration (`0003` to `0009`):

| Module | What it owns | Key rules |
|---|---|---|
| `assessments` (extended), `compliance` | Draft/publish versions, AI-assisted drafting, numeric/URL/file deliverables, reference files, pilot reviews, notices, acknowledgements, support requests | Files are checked by content and always marked by a person; notices are versioned and acknowledgement is not consent |
| `workforce` | Weekly availability, recurring and one-off allocations, staffing requests, reservations, scheduler runs, profile refresh | Saturday-to-Saturday week in `OPERATIONAL_TIMEZONE` (default Europe/London); total, commitments, allocations, reservations and spare kept apart; lock order request → availability → membership → reservation ([ADR 0003](adr/0003-operational-week-and-capacity-ledger.md)) |
| `sourcing` | Job visibility (public, internal, invite-only), job invitations, recommendations, campaign/agency/referral links, visits, attribution, funnel | Visibility enforced in every job query; a link only attributes, it never grants access; referral credit goes to whoever brought the expert to that job or project (an ops invitation credits that ops user, a link credits its agency, campaign or referrer; found in the pool or via their own link: no credit; with no invitation and no link for that job, a sign-up link counts only if it names that same job, otherwise the sign-up source is never a fallback; a membership's credit comes from an application made before the invitation, else the inviting ops user; agency and outbound links always name a job, and only campaign links may be general, for reporting); visitors hashed with HMAC |
| `hub`, `assistant`, `expert_dashboard` | Project Hub resources, the support assistant, the expert home summary | Hub access by membership and audience; assistant over allowlisted read-only functions ([ADR 0004](adr/0004-read-only-support-assistant.md)) |
| `earnings` | Work records, payouts, performance feedback, payment policy per project, `TaskPlatformProvider` | Four-eyes approval, rate snapshots, per-currency totals, simulated data labelled ([ADR 0005](adr/0005-earnings-and-mock-task-platform.md)) |
| `interviews` | Templates, sessions, written and recorded answers, AI suggestions, human decisions | Text-only AI evaluation on separate dimensions, no voice inference ([ADR 0006](adr/0006-reduced-scope-async-interviewer.md)) |
| `compliance` (policy service) | Platform-mandatory policies, versioned project policies, recorded declarations, dry-run checks, integration status | One hierarchy (platform > project > assessment > proposal); a lower level cannot weaken a protected rule; outcomes allowed / warning / human_review / blocked with structured findings ([ADR 0007](adr/0007-shared-compliance-policy-and-integrity.md)) |
| `proposals` | Versioned proposal forms (steps, roles, categories, limits, declarations), server-side drafts, profile prefill, ops decisions | At most two open (draft or submitted) proposals per expert across all forms, with the limit taken from the form being started; approving a proposal never awards a qualification ([ADR 0008](adr/0008-proposals-separate-from-qualification.md)) |
| `integrity` | Submission signals (duplicate files, similar answers, profile inconsistency, detector), reviewer notes, follow-ups, expert responses, decisions | Signals are evidence for a person, never a score; no automatic penalty; detector disabled by default |
| `interviews` (library, PR #5) | Interview definitions and immutable versions, catalogue, job/project interview requirements, transitions, timed and adaptive sessions, AI drafts | A pass qualifies for that exact version; version changes are explicit audited transitions; server-side deadlines ([ADR 0010](adr/0010-versioned-interview-library.md)) |
| `assistant` (restricted mode, ops context, PR #5) | Server-decided mode, isolated context, guard check, assistant events; ops page context and subject selector | Rules before any model call, fail closed on guard failure ([ADR 0009](adr/0009-restricted-assistant-mode.md)) |
| `jobs`, `projects`, `proposals` (workspaces, PR #5) | Structured job descriptions and AI drafts, application and project workspaces, proposal guidance and files, account preferences | An AI-drafted description needs human review before publishing; pay is labelled advertised vs offered vs accepted; proposal deadlines are enforced on the server |
| `ai_usage` | `ai_calls` log of model calls for every LLM capability, including CV extraction and grading | Capability, model, prompt version, tokens, cost, latency; per-capability model settings. Not a complete billing record: a CV extraction whose output fails validation can raise before its row is written, and a live interview stores one aggregate usage record per call (tokens) rather than one row per model turn, without cost or latency |
| `interviews` (live, PR #5 and #7, experimental) + `backend/live_agent` | Live rooms, consent, server deadlines, progressively saved transcripts, technical endings, per-question evaluation (`interview-eval-v2`); a separate Pipecat agent process joins the Daily room | Off by default (`LIVE_INTERVIEW_ENABLED`); camera never leaves the browser; no recording, no voice or emotion inference; a person decides ([live-interviews.md](live-interviews.md)) |

The worker also runs the workforce scheduler every minute. Its jobs are idempotent per period, so running it twice, or
from the demo command `python -m app.modules.workforce.scheduler --at <ISO time>` (refused outside local, test and
demo environments, since it writes with a simulated clock), never sends a prompt twice.

Rollback note for sourcing: once ops publish an internal or invite-only job, an API older than migration `0005` must not
serve traffic, because it has no audience check and would list the job publicly. Roll back the API only after setting
such jobs back to public or closing them.

## Project scope (PR #6)

Ops users are assigned to projects (many-to-many, audited); admins see all. A `Scope` dependency loaded on every request
filters lists and resolves each record's real project on the server (404 outside scope); five delegated permissions cover
platform tasks; payouts stay cross-project behind `finance.manage`. The web app's project switcher sends
`X-Project-Scope` and clears caches on switch. Details, the feature and permissions matrix and the implementation matrix:
[PROJECT_SCOPE.md](PROJECT_SCOPE.md); decision: [ADR 0011](adr/0011-project-scoped-operations.md).

Migration `0014` adds task-based projects (per-task pay with a min–max minutes-per-task range; capacity stays in minutes
and tasks are derived from it). Migration `0015` scopes records written before 0013 (legacy ops notifications whose
project can't be read are shown to admins only). Before a rolling upgrade, drain pre-PR #6 API instances: they ignore
project scope. Rollback notes are in [PROJECT_SCOPE.md](PROJECT_SCOPE.md#upgrades-and-rollbacks).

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

- **Retakes after expiry** are limited by the version's lifetime attempt count; ops can grant an extra attempt (audited).
- **Grant racing a final review (accepted trade-off).** If ops grant an extra attempt at the same moment another
  reviewer fails the expert's last attempt, the review can still close the step and reject the application, because
  grants and exhaustion use different lock paths (unifying them risks a lock-order cycle with submission). The grant is
  kept, so ops can see it and grant again to reopen. Low probability: it needs two ops users acting on the same expert
  within one request's duration.
- **Internal visibility** follows the expert's relationship with Aptura: an accepted platform offer or an assigned or
  completed project. An expert removed from one project usually keeps their accepted offer and so stays internal; that
  is intended, since removal is about one project, not the platform relationship.

- **Similarity** is 5-word shingle overlap, so paraphrased copying is not caught; embedding similarity is deferred.
- **Ashby, Deel and Pangram** are disabled adapters only. The local identity check and typed-name signature are not Deel.
- **Accepted review trade-offs (documented, not fixed in this PR):** replaced Project Hub files keep their old object in
  storage (no delete in `StorageProvider` yet; a post-commit cleanup job is the follow-up); a target staffing request
  marked filled stays filled if commitments later drop (ops create a new request); the capacity list omits an expert
  whose only obligation is a current-week allocation kept after their membership ended mid-week; an invitation revoked
  at the same instant as an application can still let that one application through; campaign-link lists are capped at
  500 per job (ops-made links listed first) until pagination exists; submitting an assessment finalises the answers
  shown in that editor (an older open tab submits its own view, normally after the expert reviews it; at the deadline
  it auto-submits without another review, with declarations checked earlier, and can replace newer answers saved
  from another tab); drafts have no server
  revision check, so an unsaved edit taken over from an idle tab (2+ minutes) can still overwrite a newer value saved
  from elsewhere for that one question (another tab's record is taken over only once idle, checked every 30 seconds); a
  browser upgrading from the pre-PR local-only draft restores its differing answers over the server draft once (the
  old record has no timestamp to compare); a deadline auto-submit can win against a file replacement still uploading,
  finalising the previously uploaded file; the job-description publish gate trusts the `ai_assisted` and
  `human_reviewed` flags saved with the description, so an ops editor or integration could save AI-drafted text
  without its flag or keep the review flag after changing the text (binding the review to a server-recorded draft
  revision is the follow-up; experts cannot publish either way).
- **Task-platform hours** are treated as unverified; an approver (any ops user other than
  the one who entered or imported the record) must confirm them before approving an hourly record. There is no separate
  finance role yet.

## Migrations

- `0001` initial schema.
- `0002` (Phase 2, additive and reversible): `projects.embedding_content_hash`, `project_memberships.eligibility_override`.
  Existing project vectors have no hash, so they count as stale until `python -m app.tools.reembed` runs (the seed does this
  automatically on a fresh database).
- `0003` to `0008` (final product, all additive): assessment intelligence and compliance, workforce, sourcing (existing
  jobs stay public; existing applications are attributed as inbound), Project Hub, earnings (existing projects default to
  weekly payment) and interviews.
- `0009` (refinement, additive and reversible): `project_policies`, `submission_declarations`, `submission_signals`,
  `proposal_forms`, `proposals`, `assessment_attempts.draft_saved_at`; widens `payouts.period_key` to 64 characters and
  lets `projects.payment_frequency` be `on_acceptance`. Existing projects have no project policy (platform rules apply) and
  existing attempts have no declarations recorded.
- `0010` (connected experience, additive and reversible): `jobs.details`, `proposal_forms.guidance`,
  `users.preferences`, `users.password_changed_at`, `proposal_files`, `assistant_events`, `interview_definitions`,
  `interview_versions`, `interview_requirements`, `job_interviews`, `project_interviews`, and version, timing and
  attempt columns on `interview_sessions`. Legacy interview templates become published version 1 of a library definition. Demo data for
  an existing database: `docker compose run --rm api python -m seed --connected --migrate` (outside Docker: from
  `backend/`, `SEED_DEMO=1 ENVIRONMENT=local .venv/bin/python -m seed --connected --migrate`). Legacy question `guidance` is mapped to
  `reviewer_guidance` when a template becomes version 1; templates and existing session snapshots are unchanged.
  Published versions also pin their competency list, so later edits to a definition never change a published version.

### Rolling back `0010` after the interview library has been used

`0010`'s downgrade drops everything the migration added. Before running it, know what is lost:

- **Library-native interview sessions** (started from a library version, `template_id IS NULL`) and their audio rows are
  deleted. The downgrade refuses to run while any of these exist, or any proposal upload, interview requirement,
  job/project interview link or library version beyond 0010's own backfill, unless
  `APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` is set; the error lists what would be lost.
- **Sessions started from a migrated template** are not counted by that guard (they have a `template_id`) and are kept,
  but they lose their version link, attempt number, timing, deadline, instructions and rubric snapshot.
- **Proposal file metadata** (`proposal_files`) is dropped. Proposal answers keep the file ids, but the filename, size
  and storage key needed to download those files are gone; the objects stay in S3 without a reference.
- Interview definitions, versions and requirements, job and project interview links, assistant events, structured job
  descriptions (`jobs.details`), proposal guidance, and account preferences and `password_changed_at` are dropped.

The supported procedure:

1. Stop the API and worker, and keep them stopped (a write freeze) until step 4.
2. Take a full backup. `pg_dump` needs a libpq URL, not the app's SQLAlchemy URL: drop the `+psycopg` driver suffix, for
   example `pg_dump -Fc -d "postgresql://app:…@db-host:5432/aptura" -f aptura-before-0010-downgrade.dump`. Keep the S3
   bucket's object versions, since interview audio and proposal files live there.
3. Run `APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1 alembic downgrade 0009` (only after reading the list above).
4. Before the older API serves any traffic, list every job and project that has an interview requirement (from the
   step 2 backup, since the downgrade drops those links) and put holds in place, then deploy the older API and worker. The older version has no interview gates, so those jobs and
   projects take no new applications, acceptances or assignments, and their project hubs stay closed to anyone not
   already validly assigned (or keep those workflows offline altogether). All payout actions (prepare, approve,
   advance to processing or paid) are frozen for the whole window and stay frozen until step 5's reconciliation is
   done, because the app can't tell which payouts include window earnings. Reconciliation afterwards can revert a
   status but can't take back what an ungated expert has already seen.
5. To undo the rollback, restore the dump into a fresh database
   (`pg_restore -d "postgresql://…/aptura_restored" --clean --if-exists aptura-before-0010-downgrade.dump`), point the
   services at it and deploy the newer version again. The dump does not contain anything written after the downgrade.
   Either keep the write freeze from step 1 until you decide (simplest), or, if the older version served traffic:
   stop the older API and worker again (a second write freeze), keep the downgraded database intact, reconcile its
   later writes into the restored one table by table, and switch services to the restored database before allowing
   writes again. The audit log is not a complete record of every write, so it can help find changes but is not enough
   to replay them. Rows the older version wrote lack what 0010 adds, and copying them across does not rerun 0010's
   backfill, so reconcile these explicitly before any decisions are made:
   - Templates the older version created during the window have no definition yet: first give each one a definition
     (with `legacy_template_id` set to the template) and a published version 1 copied from it, exactly as 0010's
     backfill does, so every session below can resolve its version.
   - Interview sessions the older version inserted (no `version_id`): set `version_id` to version 1 of the definition
     whose `legacy_template_id` is the session's template, and give each the next `attempt_no` for that expert and
     version. Sessions that already existed before the downgrade keep the `version_id` and `attempt_no` they have in
     the restored database (a session started from version 2 also carries the template id), but merge the older
     version's changes to their old-schema fields (status, answers, outcome, decision and timestamps) into them.
   - Timed sessions are not reconciled field by field: the older version does not enforce the duration (it checks
     only `due_at`), may move an invited session to `in_progress` without `started_at`, and does not record when each
     answer was saved, so late work can't be told apart from on-time work. Every timed session the older version
     started, saved answers to, submitted or decided during the window is quarantined instead: copy it across with
     status `voided` and `voided_reason` "rollback window: timing not enforced", keeping its answers for reference, so
     it satisfies no requirement and reaches no decision. Ops then invite the expert again (a voided attempt doesn't
     count against the attempt limit).
   - Any untimed session, new or existing, that was passed during the window: set `valid_until` to `decided_at` plus its
     version's `validity_days`, then re-check that expert's pending interview requirements, since the pass may
     satisfy them.
   - Applications and memberships created during the window have no interview requirement rows, which looks the same
     as an intentionally grandfathered record. List them by `created_at` after the downgrade, and give each the
     requirements its job or project had at the time it was created (from the restored link tables and the transition
     audit entries), not the current ones. Hold those records back from decisions until this is done.
   - Existing applications and memberships the older version accepted, staffed or assigned during the window skipped
     the interview gate. Before restoring service, list every such status change (from the audit log and `updated_at`)
     and re-check it against the record's interview requirements as they stand now, treating every requirement that
     isn't currently satisfied (pending, or a pass that expired during the window) as unmet. Anything with an unmet
     requirement goes back to its previous status until the expert passes; there is no "held" assigned state, and
     `assigned` alone grants project access, so an ungated assignment is never left in place. Reverting also restores
     `assigned_at` to its value in the restored database (empty if the membership had never been assigned), so
     earnings no longer count the ungated weeks as engaged.
   - Earnings written during the window (work records and payouts for ungated weeks) are not corrected by hand in the
     database. All payout actions stay frozen (step 4) until finance has reconciled every payout that contains a window
     record; the app can't identify those payouts, so the freeze is global rather than per project. The app has no correction path for
     an approved record or a prepared payout yet (there is no finance role, see Known limits), so that reconciliation
     (re-approval of a changed payout, recomputed totals, recovered payments and their ledger entries, and the audit
     trail of each change) is a finance procedure outside this note. Records for weeks that were validly assigned
     before the window are untouched.

Timed interviews accept saves for a 15-second grace period after the deadline (`GRACE_SECONDS` in
`interviews/service.py`), so an answer sent as time runs out is not lost to network latency; anything later is refused
and the session is closed as timed out.

- `0011` and `0012` (live interviews, PR #5): live room, transcript and agent heartbeat tables, then room end tracking.
  The 0011 downgrade refuses to drop live transcripts unless explicitly allowed.
- `0013` to `0017` (project-scoped operations, PR #6): ops project assignments and delegated permissions, task-based
  projects, scoping of legacy notifications and audit events, quarantine of unscoped notification writes, and the
  platform alert audience. Upgrade and rollback notes: [PROJECT_SCOPE.md](PROJECT_SCOPE.md#upgrades-and-rollbacks).
- Checked in the release audit: empty database to head, full downgrade and re-upgrade, and an upgrade from the PR #5
  release (`0012`) with its demo data; `alembic check` is clean and guarded by `tests/test_release_audit.py`.

## Next steps (ordered backlog, one PR each)

1. Automated retention, subject-access export and erasure (see [COMPLIANCE.md](COMPLIANCE.md)).
2. A real `TaskPlatformProvider` for the client's task platform, and email notifications through SES.
3. Transcription for interview audio, only after an accuracy review across accents; until then audio stays human-only.
4. CDK stack for the AWS mapping above, with CI running the API tests, Playwright and the extraction eval.
