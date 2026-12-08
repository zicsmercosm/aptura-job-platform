# Project-scoped operations (PR #6)

Operations staff work on the projects an admin assigned to them. Admins see everything. Every rule below is enforced in
the backend. The project switcher in the web app only chooses which of the user's projects a page shows: it is never
the access control. See [ADR 0011](adr/0011-project-scoped-operations.md) for the reasoning.

## Roles and scope

| Role | How they get it | Scope |
| --- | --- | --- |
| Admin | The `admin` role on the user | Every project, plus "Shared platform work". Assigns and revokes ops access. |
| Project ops | Active `ops_project_assignments` rows (many-to-many, audited, history kept) | Only the assigned projects. No assignments: an empty state and empty lists, never everything. |
| Delegated platform permission | `ops_permissions` row granted by an admin (audited, revocable) | Adds one platform task on top of project scope (see below). |
| Expert | Their own account | Only their own records. Unchanged by this PR. |

Delegated permissions (`access/scope.py`):

| Permission | Allows |
| --- | --- |
| `projects.create` | Create projects. The creator is assigned to the new project. |
| `library.manage` | Create, edit and publish shared assessments and interviews (published versions stay immutable). |
| `talent.manage` | The general talent pool: evergreen jobs and applications, full expert records, platform onboarding (identity review, MSA), general sourcing campaigns, integrity signals. |
| `compliance.manage` | Compliance owner: approve policy templates and review custom project policy requests. |
| `finance.manage` | Prepare and advance payouts. A payout combines an expert's approved work across projects, so it is independent of project access. |

Revoking a permission names the grant the admin's page showed (`DELETE /admin/ops-users/{id}/permissions/{perm}?grant_id=`).
If another admin revoked and re-granted it since the page loaded, the stale toggle is refused with 409 `grant_changed`
and the page reloads, so it never revokes (or audits as revoked) a replacement grant the admin didn't see.

### How a request is scoped

1. `ops_scope` (a FastAPI dependency) loads the user's active assignments and permissions on **every request**, so a
   revocation applies to the very next call.
2. The `X-Project-Scope` header (`<project id>`, `all` or `platform`) narrows the view. A project the user can't access
   is a **403 `project_scope_forbidden`**; the header can never widen access.
3. Record endpoints resolve the record's **real project on the server** (`access/resolve.py`: project, job,
   application, membership, offer, staffing request, attempt, interview session, integrity subject, work record) and
   answer **404** when it is outside the user's projects, so other projects' ids are not confirmed. Ids in the body or
   query (for example `project_id` on a filter) are checked the same way.
4. List endpoints filter with `scope.where(column)`; shared platform rows (no project) need the matching delegated
   permission (`where_or_platform`).
5. Notifications for project events go only to that project's ops and admins (`notifications.ops_recipients`).
6. Audit events carry the project id.

## Feature and permissions matrix

Legend: **A** admin, **P** project ops on an assigned project, **D:x** holder of delegated permission x, **E** the
expert themself. "Revocation" is what happens on the next request after an admin removes access.

| Feature | Scope type | View | Create / edit | Publish / approve | Delete | On revocation | Backend / UI | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| Projects | Project | A, P | A, D:projects.create | n/a | Never deleted (closed) | 404 on the project and everything under it | Same rules both | Done |
| Ops access (assignments, permissions) | Platform | A | A | n/a | Revoke only, history kept | n/a | `/admin/*`, Team access page (admin only) | Done |
| Project jobs and applicants | Project | A, P | A, P | A, P | Archive | 404 | Same | Done |
| Evergreen (general) jobs and applicants | Platform | A, D:talent.manage | same | same | Archive | Hidden | Same | Done |
| Ranked matches, comparison | Project | A, P | n/a | Invite: A, P | n/a | 404 | Same | Done |
| Talent pool search | Shared | A, P (summary), D:talent.manage (full) | Pools: D:talent.manage | n/a | n/a | Summary only | Same | Done |
| Expert record | Shared | Full: A, D:talent.manage. Project: P sees their projects' records only. Others: purpose-limited summary | n/a | n/a | n/a | Falls back to summary | Same | Done |
| Multi-project expert hours | Shared | P sees aggregate committed hours, never other projects' names or rates | n/a | n/a | n/a | n/a | Same | Done |
| Assessments and interviews library | Shared | A, P (published) | A, D:library.manage | A, D:library.manage | Versions immutable | Can still reference published versions in own projects | Same | Done |
| Attempts, interview sessions, reviews | Project of the job/membership | A, P (any linked project) | n/a | Decide, void, adjust: A, D:talent.manage, or P assigned to every project the action can change (every requirement on the version for that expert, whatever its status; otherwise `409 decision_spans_projects`). The check runs under the expert-row lock every requirement creator takes, so no requirement can join between the check and the write. Reads use the projects the result counts for | Void with reason | 404 | Same | Done |
| Offers, onboarding board | Project of the job | A, P; platform onboarding D:talent.manage | Send/withdraw: A, P | n/a | Withdraw | 404 | Same | Done |
| Identity review, MSA template | Platform | A, D:talent.manage | same | same | n/a | Hidden | Same | Done |
| Staffing requests, staffing interest | Project | A, P | A, P | Offers: A, P | Close | 404 | Same | Done |
| Capacity view | Project | A, P (their projects' members; others' commitments only as totals) | Experts set their own | n/a | n/a | Hidden | Same | Done |
| Project hub resources | Project | A, P, members (E) | A, P | n/a | Archive | 404 | Same | Done |
| Compliance: platform safeguards | Platform | Everyone | Code only (locked) | n/a | Never | n/a | Same | Done |
| Compliance: approved templates | Shared | A, P | D:compliance.manage | Second person (D:compliance.manage or A) | Retire | n/a | Same | Done |
| Compliance: project policy draft and publish | Project | A, P | A, P (approved templates only) | A, P | Discard draft | 404 | Same | Done |
| Compliance: custom requests | Project, reviewed globally | Requester's project ops; reviewers D:compliance.manage | A, P | Reviewer who is not the requester | Withdraw | 404 | Same | Done |
| Integrity review | Project of the subject | A, P | n/a | Decide: A, P | n/a | 404 | Same | Done |
| Proposals | Project | A, P | Expert submits | Decide: A, P | n/a | 404 | Same | Done |
| Work records, performance feedback | Project | A, P | A, P | A, P | Correct with reason | 404 | Same | Done |
| Payouts | Cross-project | A, D:finance.manage | same | same | n/a | Independent of project access | Same | Done |
| Sourcing links and funnel | Project of the job; general campaigns are platform | A, P; general D:talent.manage | same | n/a | Deactivate | 404 | Same | Done |
| Support requests (expert-raised) | Project, or platform | A, P; platform D:talent.manage | n/a | Resolve: same | n/a | 404 | Same | Done |
| Ops assistant | Selected project, or the user's portfolio in "All" (an attempt's declarations only from projects in view; others as a count) | A, P | Read-only | Never publishes | n/a | 403 on the stale scope | Same | Done |
| Dashboard and notifications | Scoped counts | A, P | n/a | n/a | n/a | Counts shrink | Same | Done |
| Scheduler run | Platform | A | n/a | n/a | n/a | n/a | Same | Done |

## Project switcher

- In the header on every ops page; inside the menu drawer on mobile.
- Admins: "All projects", each project and "Shared platform work". Ops: their projects (and "Shared platform work" with a
  delegated permission). The selection is remembered per user in local storage and re-validated on load.
- Switching sets the scope header, cancels and removes every cached query, increments a scope epoch so any answer still
  in flight is dropped (`StaleScopeError`), and remounts the page so local state (assistant answers, forms, selections)
  is cleared. Query keys include the scope.
- A 403 `project_scope_forbidden` (access revoked meanwhile) reloads the user's projects and moves them to a valid one.

## Compliance workspace (four tiers)

1. **Locked platform safeguards**: in code (`compliance/policy.py`), shown on every project, cannot be switched off.
2. **Approved templates**: versioned; a compliance owner drafts, someone else approves; approving retires older versions.
   Five defaults are installed: no AI-written briefs, strict assistant, client confidentiality, personal-data handling,
   clinical judgement.
3. **Project configuration**: project ops pick approved templates, add declarations, and choose the workflows the policy
   applies to (proposals, assessments, interviews, onboarding, staffing). The preview shows the composed rules, the
   expert-facing text and the impact (next version, new or removed declarations, active members who will re-acknowledge).
   Publishing creates a new immutable version; earlier versions and their acknowledgements stay in history. A stale
   draft (someone published meanwhile) is a 409.
4. **Custom requests**: anything a template doesn't cover, optionally drafted with the assistant, goes to a compliance
   owner. The requester can't approve their own request. Approval creates a project-only template that ops can then
   select.

The assistant explains, recommends templates and drafts wording. It is read-only, cannot publish, and only sees the
selected project.

## Staffing interest and spare capacity

- A staffing request can carry an opportunity (title, summary, rate, currency, unit). Ops build candidate groups from
  the existing matching and eligibility services: current members, qualified non-members, and experts whose
  availability is unknown.
- Experts see an **Additional work opportunities** card beside their availability form (half width each on desktop,
  stacked on mobile). It shows the opportunity without the client project name.
- Capacity is integer minutes per Saturday–Friday operational week (Europe/London). Spare capacity is **confirmed**
  when the expert confirmed their weekly total, otherwise **indicative**. A labelled illustrative 40h is shown when
  nothing is known; 40h is never assumed in calculations.
- Earnings estimate = interested hours × rate, with the rate snapshotted on the interest row. Once the expert has
  answered, both the expert and ops see that snapshot (live terms show only before an answer). Fixed rates show the
  compensation without an estimate; task-based projects show a range (below). Different currencies are never added
  together.
- An interest's status shown on a read is derived, never written by the read: after the response deadline an open
  interest shows as expired, but an interest with an offer always shows the offer. A replacement offer (after the
  expert declined or withdrew) is linked to the interest, so its answer updates it. Hours that round to zero minutes
  are refused. Candidate groups list experts not yet asked first and say how many more each group holds.
- A project policy that covers staffing offers asks its declarations when the expert accepts the offer. They are
  recorded only if the acceptance goes through; a refused acceptance (for example a newly confirmed integrity finding)
  leaves them unconfirmed, so the next offer asks again.
- Compensation is fixed by the expert's first answer (interested, declined or withdrawn; `responded_at` marks it):
  any later answer keeps the rate, basis and task range saved then. Before a first answer the card shows live terms,
  even if an unanswered offer was made and lapsed meanwhile.
- The card sends the terms it showed. A first answer must carry them (`422 shown_terms_required` otherwise) and is
  refused with `409 terms_changed` if the live terms changed since the card loaded (the card reloads), so the saved
  snapshot is always what the expert saw.
- An offer to an expert whose opportunity closed at the response deadline (the request still open) is linked to it,
  so the card and the offers list agree. The offer hooks flush, then lock and re-read the interest row.
- The expiry sweep locks offers before interests (a withdrawal does the reverse), so it skips an offer whose interest
  another transaction holds and closes it on its next run, instead of waiting: the two can never deadlock.
- An offer that expires unanswered or is released isn't an answer: the card returns to what the expert last said
  (interested, declined, withdrawn, or not answered yet), so it never counts as new interest.
- Withdrawing just after the linked offer's deadline (before the sweep) expires the offer and records the withdrawal.
  Withdrawing with an offer locks the membership, then the offer, as the offer flow does.
- Rolling deploys: the expiry sweep also repairs interests still showing an offer that another writer (for example an
  older worker) already closed, so cutover or rollback leaves no stale "offer issued" cards.
  A withdrawal does the same for its own offer before recording anything: if that offer was already accepted, the
  withdrawal is refused (409 `interest_closed`) and the card shows "accepted"; a declined or lapsed one is reconciled
  and the withdrawal is then recorded.
  It also settles offers for the same opportunity that an older API made without linking them to the interest:
  an accepted one refuses the withdrawal the same way, open ones are declined (or expired if past their deadline).
  If a live newer offer is linked, an earlier unlinked acceptance never takes its place on the card, so the newer
  offer's answer still updates it. Declining or updating interest is refused (409 `offer_outstanding`) while an
  unlinked offer is open.
- A withdrawal sends the offer its card showed (`shown_offer_id`); if another offer is linked now (for example a retry
  of a withdrawal that already went through, after ops made a replacement offer) it is refused with 409
  `offer_changed` and the card reloads, so a replay never declines a linked offer the expert hasn't seen. A withdrawal
  is an opt-out of the whole opportunity, though: it also declines open offers an older API created without linking
  them (the card can't show those), as described above.
- Unlinked offers past their deadline (not yet swept) are expired when the expert answers, so they never block a
  decline. If a linked newer offer lapses or is released while an earlier unlinked acceptance exists, the card shows
  that acceptance instead of going back to "interested". Closing or cancelling the request does the same (an
  accepted offer, linked or not, keeps the card on "accepted").
- A withdrawal also sends the card's `version` (`shown_version`, which changes with every answer or offer): a replayed
  withdrawal after a later answer is refused (409 `offer_changed`) instead of undoing it.
- Member-only details on an opportunity card (the client project's name, the request's notes) follow current
  membership; the membership saved when the expert was targeted is history only. Ending a membership releases its
  open offers and updates their cards in the same transaction, unless an expert's withdrawal holds that card right
  now: it never waits for it (that could deadlock), and the withdrawal or the next expiry sweep reconciles it.
- Lock order for staffing has two paths. Ops writers (membership end, request close, the expiry sweep) lock offers
  (reservations) before interests, and write the offers they release before touching any interest. An expert's
  answer (`interest.respond`) goes the other way: request, expert, availability row, then the interest, and only then
  memberships and offers, including the unlinked offers it checks. The two can't deadlock because request close and
  an answer both lock the request first (so they serialise), and membership end and the sweep take an interest only
  with `SKIP LOCKED` (`locked_by_another`): if an answer holds the card they skip it instead of waiting, and the
  answer or the next sweep reconciles it.
- An acceptance never takes a request past its target: if the request now needs less (a task range was narrowed, or
  other offers filled it), the offer is released and the expert gets `409 request_filled`; ops can make a smaller one.
  Acceptances take a per-project advisory lock (`staffing.lock_project_commitments`) before that check. Everything
  that can add to the committed total takes it too: assigning a member (recurring hours), changing the project's
  dates, and reopening it. Those writers lock the project row `FOR NO KEY UPDATE` first, then the advisory lock; the
  acceptance holds the advisory lock while its allocation insert takes `FOR KEY SHARE` on the project row, which
  `FOR NO KEY UPDATE` allows, so the two orders can't deadlock.
- An offer an older API issued and accepted (during a rollback) never links the card. Once the upgraded API is back,
  every expiry sweep shows such an acceptance on the card (unless the card shows a live offer issued since), so it
  stops counting as interest after the hours are committed.
- An offer issued after the linked offer's deadline (before the expiry sweep marks it) takes over the interest, so
  accepting it, declining it or withdrawing acts on the live offer.
- One response per expert, request and week (unique constraint). Statuses: awaiting response, interested, declined,
  withdrawn, offer issued, accepted, expired. Offers never exceed the expert's global capacity; acceptance reduces the
  request's open demand.

## Task-based projects

A project is paid per hour (default) or per task (`pay_basis`). On a task-based project ops set the range one task
takes, `min_minutes_per_task` to `max_minutes_per_task` (1–480 minutes, both required). Capacity stays in minutes
everywhere; tasks are derived from it.

- **Demand in tasks**: a staffing request on a task-based project can give `tasks` instead of `hours`; it is planned at
  the slowest pace (tasks × max minutes), so the plan never assumes the fast end. The request shows required and
  remaining tasks as ranges. When ops change the range, every current or future request given in tasks is retargeted
  at the new maximum (audited as `staffing_request_retargeted`, status re-evaluated, so a filled request can reopen);
  past weeks and closed requests keep their history.
- **Expected tasks and earnings**: for spare minutes `m`, expected tasks are `m ÷ max` to `m ÷ min` (whole tasks), and
  the earnings estimate is that range × the per-task rate. The range is snapshotted with the expert's answer.
- **Ranking**: matches show tasks that fit next week; the filter `min_spare_tasks` uses the low end of the range.
- **Invitations and jobs** default their rate unit to the project's pay basis.
- Demo: `Vela: per-task code review` (8–15 minutes per task, USD 4.50 per task) with a 500-task request. Visible to
  admins and Marcus; no project-ops assignment.

## Ranking (policy `match-v3`)

Unchanged principles: deterministic; `fit = Σ(weight × score) / Σ(known weights)`; coverage shown; mandatory skills and
minimum years are guards (eligible, unknown, ineligible), never scores.

- **Presets**: Balanced (default: skills 35, domain 25, assessments 20, experience 15, past performance 5), Skills
  first, Quality first, Experience first.
- **Custom weights**: whole numbers 0–100 per feature (`w_<feature>`); 0 leaves the feature out; at least one above 0.
- **Filters**: eligibility, ready to assign, minimum fit, minimum coverage, required skills (aliases count), minimum
  spare hours next week, confirmed availability only, holds every required qualification (expired passes count as
  missing), hide low evidence.
- **Sort**: fit (default; eligibility first, then fit, coverage, name), coverage, spare hours, experience, name.
  Unknown values sort last, and fit keeps eligibility groups in order in both directions. Only the requested sort
  value is computed. Paginated (50 per page). A required qualification counts while any pass of it is still valid,
  even if a newer pass has expired.
- **Compare**: 2–4 experts side by side with feature scores, guards, availability and qualifications.

## Implementation matrix

| Item | Priority | Status | Backend enforcement | UI | Tests | Limitations |
| --- | --- | --- | --- | --- | --- | --- |
| Ops ↔ project assignments, audit, history | P0 | Done | `access/service.py`, migration 0013 | Team access page | `test_project_scope.py` (assign, revoke, audit) | No bulk assignment |
| Scope on every ops endpoint | P0 | Done | `ops_scope`, `access/resolve.py` | n/a | `test_project_scope.py` (direct ids, header, jobs, dashboard, notifications) | n/a |
| Delegated platform permissions | P0 | Done | `require_permission` | Team access checkboxes | `test_platform_tasks_need_a_delegated_permission` | Fixed list of five |
| Expert record purpose limitation | P0 | Done | `resolve.expert_access` | Talent pool, expert page | `test_multi_project_expert_record_hides_other_projects` | n/a |
| Project switcher, cache and assistant isolation | P0 | Done | Header validated per request | Header and mobile drawer | `e2e/project-scope.spec.ts` | Selection is per browser |
| Revocation on next request | P0 | Done | Loaded per request | Redirect on 403 | `test_revocation_takes_effect_on_the_next_request_and_is_audited`, e2e | n/a |
| Scoped, non-redirectable assistant | P0 | Done | Context from scope, not message | Compliance and other pages | `test_assistant_uses_the_selected_project_and_cant_be_redirected` | Fixture answers are templated |
| Capacity isolation | P0 | Done | Other projects only as totals | Capacity page | `test_staffing_interest.py` | n/a |
| Scoped compliance | P0 | Done | `compliance/workspace.py` | Compliance workspace, project Policy tab | `test_compliance_workspace.py`, e2e | No document upload for templates |
| Ranking presets, filters, sort, pagination | P1 | Done | `intelligence/matching.py` | Ranked matches tab | `test_ranking.py` | Presets are fixed in code |
| Comparison | P1 | Done | `/ops/projects/{id}/compare` | Compare modal | `test_compare_side_by_side_and_scope` | Up to 4 experts |
| Opportunity cards and staffing interest | P1 | Done | `workforce/interest.py` | Staffing panel, expert card | `test_staffing_interest.py`, e2e | Email notification is in-app only |
| Compliance builder, templates, custom requests | P1 | Done | `compliance/workspace.py` | Compliance workspace, review queue | `test_compliance_workspace.py` | n/a |
| Task-based projects (per-task pay, min/max minutes per task) | P1 | Done | `projects/service.py`, `workforce/*`, `intelligence/matching.py`, migration 0014 | New project form, staffing panel, ranked matches, expert opportunity card | `test_task_based.py`, `e2e/task-based.spec.ts` | Pay is per accepted task; the task count is an estimate |
| Demo login buttons | P1 | Done | n/a | Sign-in page | `e2e/task-based.spec.ts` | Synthetic accounts only |
| Analytics | P2 | Not done | n/a | n/a | n/a | Out of scope for this PR |

## Upgrades and rollbacks

- **Mixed fleets.** A backend from before PR #6 ignores the `X-Project-Scope` header and project assignments, so during a
  rolling deploy it would answer ops requests unscoped. Drain every pre-PR #6 API instance before ops users sign in to
  the upgraded web app (or deploy API and web together behind a maintenance window).
- **Legacy notifications (migration 0015).** Before 0013, project events went to every ops user with no project id.
  The upgrade sets the project from the notification's link where it can (`/ops/projects/<id>`, `/ops/jobs/<id>`);
  a job link counts only if the job was never edited (the old API could move a job, the alert does not record the
  project it was sent for, and timestamps can't order an edit against an alert). The remaining pre-0013 ops notifications are marked
  `scope_unresolved` and shown to admins only. Experts' own
  notifications are untouched. Support-request and job-invitation audit events get their project too.
- **Platform alert audience (migration 0017).** A platform-level ops notification (no project) stores the platform
  permission it was sent for and is shown only while the reader still holds it, so revoking `compliance.manage` also
  hides custom policy request alerts already delivered (talent.manage for identity reviews, MSA signatures and other
  talent alerts; library.manage for pilot feedback). The upgrade labels existing platform alerts from their kind,
  so a downgrade then re-upgrade restores the labels the downgrade dropped; experts' own notifications and
  quarantined legacy rows are left alone.
- **Old producers after the upgrade (migration 0016).** A pre-PR #6 worker or API still running during the rollout
  writes project notifications without a project id. The flag's database default is now `true`, so those rows are
  admins-only (never platform-level for every ops user); current code always sets it explicitly. Stop old producers
  as well as old readers, then admins can clear or act on anything quarantined meanwhile.
- **Rolling back to a pre-PR #6 API.** The old API has no project scoping at all: as a producer it broadcasts every
  project event (new applications, invitation responses, ...) to every ops user, and as a reader it shows every
  notification addressed to the caller, ignoring assignments, quarantine (0015/0016) and platform audiences (0017).
  No cleanup can make it enforce scope, so a rollback returns to the pre-PR access model. The control is who can sign
  in to ops while it runs:
  1. While the PR #6 API still serves traffic, prepare the admin who keeps ops running: confirm at least one admin
     account can sign in and also holds the `ops` role (the old API sends every ops alert to users with the `ops`
     role, so an admin without it would receive nothing), and in that admin's account settings unmute every alert
     group (the old API also skips muted kinds, so a muted group would reach no one once the other ops users are
     removed). Account settings are saved through the API, so this must happen before step 2.
  2. Stop every PR #6 API and worker (no scoped writer or reader runs from here on).
  3. While the ops roles still exist, run `python -m app.tools.prepare_rollback --staff-alerts` (counts) and then with
     `--apply`. It deletes the ops notifications the scoped inbox already hides from their recipient, and every staff
     alert (back-office link or platform audience) of every non-admin user: the ops users about to be demoted and
     anyone who lost the `ops` role earlier. The old API shows anyone their own notifications, so they could otherwise
     still read them. Their personal and expert-facing notifications are kept, quarantined or not. It also lists and
     releases open staffing offers the old API would let be accepted past what the work still needs (it accepts any
     open offer without rechecking demand): every offer on a target request, whose room depends on the project's
     committed minutes, which the kept admin can still change; and an incremental request's offers beyond what it
     still needs (its oldest live offers are kept up to the remaining minutes). An offer an answer would release now
     (an integrity violation confirmed after ops reviewed the expert) uses no budget and is released too, since a
     dismissal on appeal on the old API would make it acceptable again. Offers past their deadline use no budget and
     are left to the expiry sweep. An offer awaiting a staffing declaration is kept: on the old API the member makes
     it first on the project's declarations page, then accepts. Known limitation: the old API asks every declaration
     of the latest project policy, including ones published only for interviews or other workflows, so a member may
     have to make those too before accepting during the rollback.
     Make fresh offers after step 6. It reads project assignments by the ops role, so it must run before step 4.
  4. Save the list of every non-admin user holding the `ops` role (including ops users with no assignment or
     permission), then put the back-office in admin-only mode: remove the `ops` role from each of them. Their
     assignments and permissions stay in `ops_project_assignments`/`ops_permissions`. Experts are unaffected. On the
     upgraded API a user without a staff role never reads staff alerts addressed to them earlier either.
  5. Route traffic to the old API. Letting project-scoped ops users work on it is an explicit decision to accept that
     every ops user sees every project.
  6. To return: deploy the PR #6 code again (the schema never left head), then restore the `ops` role to the users
     saved in step 4. Personal alerts the old API wrote meanwhile carry the quarantine default (0016) but stay visible
     to their recipient, also once an expert who is also an ops user gets the role back; any ops alerts it wrote
     (back-office links) are quarantined (admins only) until an admin acts on them.
- **Schema downgrades are not a supported rollback path.** The old API runs on the upgraded schema (every PR #6
  migration is additive), so an app rollback keeps the schema at head. Downgrading through 0013–0017 destroys state
  no export in this runbook restores: project assignments and delegated permissions with their history, the
  compliance workspace (policy requests, drafts, templates, published-policy metadata and template references),
  notifications' `project_id`, task-based pay (`projects.pay_basis`, the task-range columns, `staffing_requests.tasks`
  and the staffing interest task-range fields). Do it only from a verified full database backup with a tested
  restore plan. The 0013 downgrade refuses to run while any of that data exists unless
  `APTURA_ALLOW_DESTRUCTIVE_DOWNGRADE=1` is set (as 0011 does for live transcripts). If it happens anyway, 0015 restores notification projects from `/ops/projects/<id>` and
  `/ops/jobs/<id>` links on re-upgrade and quarantines every other back-office alert without a project (admins only),
  so a lost project scope is never relabelled as a platform alert.
- The onboarding board shows a `talent.manage` holder every candidate in the All projects view, with or without
  project assignments (they run platform onboarding and can review any identity); selecting a project narrows it.
  Readiness blockers shown outside the talent-pool owner's view never include an identity review's reason.

## Demo logins (synthetic)

All use the demo password. `python -m seed --scoped --migrate` adds them to an existing database without resetting it.

| Login | Access |
| --- | --- |
| `ops@aptura.dev` | Admin: every project |
| `ops.atlas@aptura.dev` | Atlas only |
| `ops.meridian@aptura.dev` | Meridian only |
| `ops.multi@aptura.dev` | Atlas and Meridian, plus `talent.manage` |
| `ops.unassigned@aptura.dev` | No projects (empty state) |
| `compliance@aptura.dev` | `compliance.manage` (reviews templates and custom requests) |
| `finance@aptura.dev` (Marcus Reid) | Every demo project plus `finance.manage` |

The sign-in page lists these accounts (and the demo experts) as one-click buttons: pressing one fills in the email and
password, and the person presses **Sign in**. Synthetic demo accounts only.
