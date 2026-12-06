# ADR 0007: One compliance policy service, and integrity signals that only inform people

- Status: accepted (final product refinement, December 2026)

## Context

Declarations, permitted-tool rules, sensitive-data checks and independent-work restrictions were spread across
assessments, projects and the assistant. Each check returned its own error shape, and nothing stopped a project from
setting a looser rule than the platform requires. Ops also asked for help spotting copied or inconsistent submissions
without an opaque "cheating score".

## Decision

- `compliance/policy.py` is the single place rules are evaluated. Policies form a hierarchy:
  platform-mandatory > project > assessment > proposal. Each level is versioned. `validate_level` refuses a lower level
  that weakens a protected rule or drops a parent's declaration.
- Checks run at publication, start, submission, onboarding (accepting project terms) and staffing/assignment.
- Every check returns a decision with an outcome (allowed, warning, human_review, blocked) and findings with code,
  policy id and version, severity, field, explanation and resolution. Blocked submissions save the draft first, so no
  input is lost. Human-review findings at staffing can be overridden with an audited reason.
- Declarations are recorded per subject with the policy version and a hash of the exact text shown.
- AI (Haiku 5.5 via the one OpenRouter client) may explain policies to ops and suggest follow-up questions. It never
  decides, and it receives only policy text and the minimum subject context (no reviewer notes, identity data or other
  experts' records).
- Integrity signals (duplicate file hash, similar answers, profile inconsistency, AI-content detector) are evidence for a
  person. They are never combined into a score, never change matching, and never reject automatically. A violation can
  only be confirmed after the signal was shared and the expert could respond, and never from a detector result alone.
- `AIContentDetector` defaults to disabled ("not checked"). A fixture provider exists for demos; Pangram is a documented
  extension point, to be evaluated in shadow mode before anyone sees its output.

## Consequences

- One error shape for the web app (`FindingList`), and policies that can be explained and audited.
- Rules are data, not code: no expressions, SQL or HTML in policies or forms.
- Similarity is lexical only; paraphrase detection is deferred.
