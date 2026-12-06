# PR #3 gap analysis: refinement, compliance and submission integrity

This compares the PR #3 branch (`feat/final-product-delivery`, milestones M1 to M7 plus the first CodeRabbit fix batch)
with the "Final Product Refinement, Compliance and Submission Integrity" brief. It was written **before** the refinement
work and records the starting point; the "After" column says what this refinement changed. Status values: Fully
implemented, Partially implemented, Missing, Deferred (with the reason).

## 1. Forms, assessments and proposals

| Requirement | Before | After |
|---|---|---|
| Question types: short/long text, single/multi select, numeric, URL, file | Fully (M1) | Unchanged |
| Required and optional fields | Fully (`required` per question, checked on submit) | Unchanged |
| Versioned instructions, forms, rubrics, tool policies | Fully (published versions are immutable) | Policies also carry versioned declarations |
| Binary, weighted and numeric marking | Fully (MCQ keys, weighted rubric criteria, numeric tolerance) | Unchanged |
| AI form generation, draft until ops approve, schema-validated | Fully for assessments (M1, `generation.py`) | Unchanged |
| No executable code, SQL, HTML or free-form validation expressions | Fully (Pydantic schemas, enums only) | Same rule applied to proposal forms |
| Multi-step sections | Missing | Proposal forms are multi-step (sections); assessments stay single-page |
| Required declarations | Partial (one assessment-policy acknowledgement at start) | Versioned mandatory declarations at submission |
| Server-side draft saving | Missing (answers lived in the browser until submit) | Attempt drafts and proposal drafts saved on the server |
| Prefill from the expert profile | Missing | Proposal fields can name an allowlisted profile field to prefill |
| Submission limits, category quotas | Missing | Two open proposals per expert (configurable); per-category quotas per form |
| Writer/reviewer role requirements | Missing | Proposal forms list allowed roles and per-role qualification requirements |
| Review/confirm step before submission | Missing | Proposal and assessment submission show a confirm step |
| Projects that prohibit AI-written briefs | Missing | Project policy flag; adds a declaration and restricts the assistant |

## 2. Workflow separation

| Requirement | Before | After |
|---|---|---|
| Qualification separate from task execution | Fully (assessment attempts vs. work records) | Unchanged |
| Project proposals as a third, separate workflow | Missing | Minimal proposal workflow; approving one never creates an assessment pass |
| Not hardcoding Tally | n/a | Proposal forms are generic per-project configuration |

## 3. Integration boundaries

| Requirement | Before | After |
|---|---|---|
| Task platform not rebuilt, mock labelled simulated | Fully (M5 `MockTaskPlatformProvider`) | Platform minutes are marked unverified for hourly pay |
| Ashby adapter for future sync | Missing | `RecruitingSyncProvider` protocol with a disabled provider; no live calls |
| Deel boundary documented | Missing (local ID checks and typed-name e-sign existed, unlabelled) | `OnboardingProvider` boundary documented; local checks labelled "local, not Deel" |

## 4. Payments

| Requirement | Before | After |
|---|---|---|
| Calculation method separate from frequency | Fully (`rate_unit` vs `payment_frequency`) | Unchanged |
| Hourly and per accepted task | Fully | Unchanged |
| Fixed fee | Missing | `fixed` unit: one fixed amount per approved weekly record |
| Weekly and monthly schedules | Fully | Plus `on_acceptance` (each approved record is its own period) |
| History preserved, currencies never mixed, no real payments | Fully (snapshots, per-currency payouts, external reference only) | Unchanged |
| Hours from the task platform not assumed verified | Missing | Hourly records from the platform need ops to confirm the hours before approval |

## 5. Shared compliance policy service

| Requirement | Before | After |
|---|---|---|
| One service used by both portals, builder, submissions, staffing, assistant | Missing (rules were scattered checks) | `compliance/policy.py`, called at every checkpoint below |
| Hierarchy platform > project > assessment > proposal; lower levels can't weaken mandatory rules | Missing | Enforced when a policy is saved and when it is evaluated |
| Versioned, preserved policies | Partial (assessment policy text on immutable versions) | Platform policies carry versions; project policies are versioned rows; findings name the version |
| Checks at publication, start, submission, onboarding, staffing | Partial (acknowledgement at start only) | All five checkpoints |
| Outcomes Allowed / Warning / Human review / Blocked | Missing | Implemented |
| Structured errors (code, policy id and version, severity, field, explanation, resolution) | Missing (`code`, `message`, `blocked_by` only) | `findings` added to the error shape; the UI shows them next to the field |
| Input preserved when blocked | Partial | Blocked submissions keep the saved draft |
| AI assists only, can't invent mandatory policies | n/a | Ops assistant explains backend findings only |

## 6. Assistant

| Requirement | Before | After |
|---|---|---|
| Expert mode | Fully (M4, read-only, allowlisted context) | Unchanged |
| Ops mode | Missing | Read-only ops assistant over policies and backend findings |
| Independent-work restriction enforced on the backend across routes and sessions | Partial (restricted while an attempt is in progress, from the DB, so across sessions) | Also restricted while drafting a proposal for a project that prohibits AI-written briefs, and requests to write answers are refused |

## 7. Submission integrity

| Requirement | Before | After |
|---|---|---|
| Signals: acknowledgements, file hashes/duplicates, similarity, consistency, numeric validation | Partial (duplicate-account signals on documents and emails; numeric validation) | `submission_signals`: duplicate file hashes across experts, written-answer similarity, numeric consistency, missing declarations |
| Review notes and AI-suggested follow-up questions reviewed by ops | Missing | Ops notes; Haiku suggests follow-up questions that ops edit before sending |
| Expert can respond and challenge; decisions audited | Missing | Implemented |
| Confirmed violations separate from signals | Missing | Separate `confirmed_violation` decision by a person with a reason |
| `AIContentDetector`: disabled default, labelled fixture, Pangram extension point | Missing | Implemented; "not checked" when unavailable |
| No auto-penalty, no aggregate cheating score | n/a | Enforced by design and tested |

## 8. PR #2 assessment invariants

| Invariant | Before | After |
|---|---|---|
| Attempt budget per expert and version | Implemented and tested | Recorded in `docs/INVARIANTS.md` with named regression tests |
| Sibling requirement can resume an unresolved attempt | Implemented and tested | Same |
| Late in-progress attempt still submittable, lateness recorded | Implemented, partially tested | Dedicated regression test |
| Never fail a requirement only because its last in-progress attempt is late | Implemented, partially tested | Dedicated regression test |

## Deferred

- Live Ashby, Deel and Pangram integrations: no credentials or validated contract exist (brief §2, §10 P2).
- Advanced similarity (embeddings, cross-project corpora): the build uses word-shingle overlap only.
- Multi-step sections inside assessments: proposals have them; assessments keep one page per attempt.
