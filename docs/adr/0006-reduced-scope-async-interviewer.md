# ADR 0006: A reduced-scope asynchronous AI interviewer

- Status: accepted (final product, December 2026)

## Context

The design proposed an AI interviewer. A live, voice-driven agent that scores people raises fairness and legal risk
(automated decisions, inference from voice) and was too large for the remaining time.

## Decision

- Ops write a template of up to eight questions and invite an expert. The expert answers each question in writing or by
  recording audio in the browser, then submits.
- AI only **suggests** scores, on four separate dimensions (technical accuracy, depth of reasoning, relevance, clarity),
  from **typed answers**. Evidence must be verbatim quotes from the answers; anything else is dropped. No overall AI score.
- Audio is stored for a person to listen to and is never sent to a model. There is no real transcription; the
  placeholder is labelled "Simulated transcription" and is excluded from evaluation. No voice, tone or emotion inference.
- A person records the outcome (passed, failed, follow-up) with a written reason; the decision is audited.

## Consequences

Interviews add signal without automated decisions. Adding real transcription later would need its own review of
accuracy across accents before its text could be evaluated.
