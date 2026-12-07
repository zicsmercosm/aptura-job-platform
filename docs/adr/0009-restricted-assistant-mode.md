# ADR 0009: A server-decided restricted mode for the expert assistant

- Status: accepted (PR #5, December 2026)

## Context

PR #3 made the assistant refuse everything while an expert drafted a proposal. Experts then could not ask how long they
had left or what a field meant, and the panel looked the same whether it answered, refused or failed. Ops wanted real
help with instructions and navigation during assessments, interviews and proposals, without the assistant doing the work.

## Decision

- The backend decides the mode from database state (`/me/assistant/mode`); the browser only displays it. Restricted mode
  applies while an assessment attempt or interview is in progress, or while a proposal draft is open whose effective
  policy sets `ai_written_briefs_prohibited` (otherwise a proposal draft alone leaves the expert in normal mode).
- Rules run first: write/improve/solve requests, split requests, pasted task text, continuations after a refusal and
  requests for restricted information are refused in `compliance/policy.py` without a model call.
- The model (`assistant_restricted`, versioned prompt, strict schema) gets an isolated context: candidate instructions,
  field names, guidance, permitted generic examples, policy text and only the admin snapshots the question needs.
  Hidden material (answer keys, rubrics, reviewer guidance) is loaded only to check the reply.
- Each model reply passes a deterministic overlap check and a separate guard model (`assistant_guard`). Any failure or
  "unsure" replaces the reply with a safe explanation (fail closed).
- Project policy can remove examples or the model entirely. The panel shows the notice text and styles answers,
  refusals, handoffs and errors differently.

## Consequences

Experts get help that keeps the work their own, and the refusal boundary does not depend on prompt wording alone. Each
restricted answer costs up to two model calls; the guard can over-refuse, which the live eval reports as false refusals.
