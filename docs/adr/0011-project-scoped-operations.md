# ADR 0011: Project-scoped operations

- Status: accepted (PR #6, December 2026); extends ADR 0001 and ADR 0007

## Context

Every ops user could see every project, expert record, compliance policy and payout. Aptura runs several client
projects at once with different ops leads, and client confidentiality requires that a project's staff see only that
project. Some work is not tied to one project: the general talent pool, the shared assessment library, compliance
templates and payouts.

## Decision

- **Many-to-many assignments** between ops users and projects (`ops_project_assignments`), granted and revoked by
  admins only, audited, never deleted. No user is given access to all projects automatically; the demo seed assigns its
  synthetic users explicitly.
- **Delegated platform permissions** (`ops_permissions`) for the five platform tasks: `projects.create`,
  `library.manage`, `talent.manage`, `compliance.manage`, `finance.manage`. Admins hold all of them implicitly.
- **One FastAPI dependency (`ops_scope`)** builds a `Scope` from the database on every request. Record endpoints
  resolve the record's real project on the server (`access/resolve.py`) and answer 404 outside the user's projects;
  lists filter with `scope.where(...)`. The `X-Project-Scope` header only narrows the view and is validated each time
  (403 `project_scope_forbidden`).
- **Experts are shared, records are not.** Ops without `talent.manage` see the full record only for experts with a
  relationship to one of their projects, and then only that project's records. Other projects appear as aggregate
  committed hours. Everyone else gets the purpose-limited talent summary.
- **Payouts stay cross-project** behind `finance.manage`, independent of project access.
- **The assistant takes its project from the scope**, never from the message, so naming another project or asking it to
  switch has no effect.
- **Compliance has four tiers**: locked platform safeguards (code), approved versioned templates (second-person
  approval), project configuration from approved templates (versioned publish with impact preview), and custom requests
  reviewed by a compliance owner who is not the requester. All checks stay in `compliance/policy.py`.

## Consequences

- Every new ops endpoint must take `Scope` and resolve its record through `access/resolve.py`;
  `tests/test_project_scope.py` checks direct ids on other projects.
- The web app's project switcher is a convenience; caches are keyed by scope and cleared on switch, but access control
  is the backend's.
- Ops with no projects get empty lists, not errors.
- Migration 0013 is additive. Existing ops users keep their role but see no project until an admin assigns one; the
  seed's `ensure_access` assigns the demo accounts.
