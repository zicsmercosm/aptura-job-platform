# ADR 0008: Proposals are their own workflow, separate from qualification and task work

- Status: accepted (final product refinement, December 2026)

## Context

Projects such as legal briefs need experts to propose work (a topic, an outline) before tasks exist. Reusing
assessments for this would blur "is this person qualified" with "do we want this piece of work".

## Decision

- A `proposals` module with versioned forms per project: ordered steps of typed fields (short/long text, single/multi
  select, numeric, URL), roles that require a valid qualification, categories with optional quotas, a limit on open
  proposals per expert (default two), versioned instructions and a policy that inherits the project's.
- Forms are validated by a strict schema (unknown keys refused, slug ids, prefill from an allowlist of profile fields).
  AI-drafted forms stay drafts until ops publish them.
- Drafts live on the server; submission goes through a review-and-confirm step with declarations and the shared
  compliance check.
- Deciding a proposal records only that decision. It never awards, extends or revokes a qualification, and it does not
  create task work.

## Consequences

- Three independent state machines (qualification, proposal, task work) that ops can reason about separately.
- Category quotas are per form; cross-form quotas are deferred.
