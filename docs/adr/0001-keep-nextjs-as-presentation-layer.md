# ADR 0001: Keep Next.js, as a presentation layer only

- Status: accepted (Phase 2, December 2026)
- Context owner: engineering lead for the sourcing platform

## Context

Aptura's CTO raised two concerns about the trial build: framework complexity, and business logic drifting into
Next.js (server actions, route handlers, server-side data access) so that rules live in two places. A migration to a
Vite single-page app was one option.

What the repository actually contained when this was decided:

- One Next.js App Router app (`apps/web`) for the public job board, the expert portal and the ops back-office.
- No server actions, no route handlers, no database client and no environment variables read at runtime. The only
  server-side behaviour is a rewrite of `/api/*` to FastAPI (`next.config.ts`), which keeps the session cookie
  first-party and avoids CORS.
- Every rule (permissions, state transitions, assignment guards, AI calls) is in FastAPI. The web app renders what the
  API returns, including the API's `blocked_by` explanations.

## Decision

Keep Next.js for the trial and future work, with these boundaries:

1. Next.js owns routing, layouts, themes (light, dark, system), UI state and calling the API. Nothing else.
2. FastAPI owns authentication, authorisation, domain rules, database access, AI integrations and workflow transitions.
3. No direct database access from Next.js, no server actions, and no route handlers that implement domain behaviour.
   The same-origin `/api/*` proxy stays a plain rewrite.
4. The frontend may hide or disable controls for usability, but the API re-checks every rule. UI checks are hints,
   never the enforcement point (for example, the ops UI offers an eligibility override only to admins, and the API
   refuses it for anyone else).
5. Multi-role authentication stays as is; reviewer-specific dashboards are not a priority.

## Why not migrate to Vite now

- The concern is logic placement, not the framework. The audit above shows the boundary already holds, so a migration
  would cost days and regression risk without moving any rule.
- The rewrite proxy gives same-origin cookies for free; a Vite SPA would need a separate reverse proxy (or CORS with
  credentials) to get the same security properties.
- File-based routing for three workspaces and server-rendered public job pages are useful now.

## How we keep it honest

- Review rule: a PR that adds `"use server"`, a `route.ts`, a database client, or reads secrets in `apps/web` needs an
  explicit architecture reason. A future CI check can grep for these.
- Backend tests are the source of truth for rules; Playwright covers the two-role journey and the override flow end
  to end through the proxy.
- Backend secrets (OpenRouter, AWS) are only passed to the `api` and `worker` containers, never the `web` container.

## Consequences

- Two runtimes to deploy (Node for the UI, Python for the API), as before. In AWS both run as ECS services behind one ALB.
- If Next.js ever becomes a burden, the UI can move to Vite with a reverse proxy, because no domain logic lives in it.
