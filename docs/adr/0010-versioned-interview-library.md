# ADR 0010: A versioned interview library with explicit transitions

- Status: accepted (PR #5, December 2026); extends ADR 0006

## Context

Interviews were one-off templates sent to one expert. Ops need reusable interviews that jobs and projects can require,
that experts can take without waiting for an invitation, and whose passes keep their meaning when questions change.

## Decision

- An interview **definition** has numbered **versions**. Published versions are immutable; editing creates a draft.
- A version is either in the expert **catalogue** or **invitation only**. Jobs and projects require specific versions.
- A pass qualifies for that exact version for its validity period and is reused across jobs and projects.
- A job or project requires at most one version of each interview definition (422 `duplicate_interview` otherwise).
  Open applications and memberships can hold requirements on two versions of one interview, but only through a
  transition: the owner's requirement is replaced by the new version and the old pass stays in history.
- Moving a job or project to a new version is an explicit **transition** with a reason and an audit entry. With
  `apply_to_open`, open applications go back to their steps; nobody is rejected or removed automatically. Repeating a
  transition is idempotent. Reverting the owner to its former version is itself a transition: with `apply_to_open=false`
  it affects new entrants only; with `apply_to_open=true` open records also get a step for the former version where they
  have none. A step a transition added to an open record is removed by an audited withdrawal (reason required, row and
  passes kept), and replaying the transition never re-adds a withdrawn step.
- Timed interviews keep their deadline on the server; reconnects resume it; ops can extend or void with a reason.
  Past the deadline and grace period, the ops detail, evaluation and decision finalise the attempt themselves.
- Adaptive follow-ups are generated within the version's competencies, stored with the session and capped per version.
- AI can draft a version from a brief; off-competency and protected-characteristic questions are dropped and shown,
  and the draft must be reviewed and published by a person. People decide every outcome.

## Consequences

Qualifications stay comparable over time and reusable across jobs. Editing an interview on an existing project is
available through the API and the transition flow, not yet as an inline project editor.
