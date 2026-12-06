# ADR 0004: A read-only support assistant over allowlisted functions

- Status: accepted (final product, December 2026)

## Context

Experts ask the same questions (where is my application, what hours am I committed to, when am I paid). A general chat
model with database access would answer them but could leak other experts' data, follow injected instructions found in
Project Hub text or CVs, or help during an assessment.

## Decision

- The assistant never queries the database itself. The API picks a few **allowlisted, read-only context functions** by
  page and question keywords. Each takes the expert resolved from the session and returns a small snapshot of that
  expert's own records, without contact details, ID documents, banking data, ops notes, AI analyses or answer keys.
- The system prompt treats all context as data; answers must cite the snippet ids they used, links are kept only when
  they match an allowlisted in-app route or a URL in a Project Hub resource the answer cites, and every answer offers a person (Support). No transcript is stored.
- While an assessment attempt is in progress, the assistant runs in **restricted mode**: help topics only.
- Fixture mode answers from the same snippets with a template and is labelled as such.

## Consequences

The assistant cannot take actions or answer questions outside its functions; it hands over to Support instead. Adding
a capability means adding a reviewed function, not widening a query.
