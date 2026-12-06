# ADR 0003: Operational week and a separate capacity ledger

- Status: accepted (final product, December 2026)

## Context

Ops plan staffing a week ahead. Experts work part-time across projects, and the old model kept one `weekly_hours` number
per membership. That cannot express "I can do 5 more hours next week", cannot tell spare capacity from committed time,
and lets two staffing requests take the same spare hours.

## Decision

- The operational week runs **Saturday 00:00 to the next Saturday 00:00, Europe/London**. Instants are stored in UTC;
  week boundaries are computed from the local date, so DST changes do not shift them (`workforce/calendar.py`).
- Five quantities are kept apart: **declared total** (`weekly_availability`), **commitments** (recurring allocations from
  assigned memberships), **one-off allocations** (accepted staffing offers), **reservations** (offers still open) and
  **spare** = total − commitments − allocations − reservations. They are never collapsed into one number.
- No answer means only commitments carry forward; spare capacity is never assumed. A declared total below commitments
  goes to an ops review instead of silently dropping hours.
- Staffing offers lock the request, then the expert's availability row, then create the reservation, in that order, so
  concurrent offers cannot overbook either the request or the expert.
- Prompts (Wednesday prompt, Thursday reminder, Friday urgent) and the 90-day profile refresh run from an idempotent
  scheduler keyed on job and period (`scheduled_runs` unique constraint). The banner phase is derived from server time,
  and a `preview_phase` parameter (local/test/demo only) shows any phase without changing the clock.

## Consequences

Staffing reads more tables than a single number, but every hour shown to ops has a source. New engagements still go
through project invitations; staffing offers only extend experts already assigned to the project.
