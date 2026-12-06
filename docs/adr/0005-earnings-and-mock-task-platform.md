# ADR 0005: Earnings from ops-approved records, with a mock task platform

- Status: accepted (final product, December 2026)

## Context

Experts want to see what they earned and when they will be paid. Real hours and quality data live in the client's task
platform, which we must not rebuild, and payments are made outside this system.

## Decision

- A `WorkRecord` is one membership-week. It snapshots the rate, currency, unit and terms version in force that week,
  records its provenance (manual entry or provider, external reference, simulated flag), and needs approval by a
  **different ops user** than the one who entered or last corrected it. Approved records are never edited.
- Payouts group approved records per expert, currency, frequency and closed period (weekly, or monthly with a cutoff
  day). States: pending → approved (four-eyes again) → processing → paid, with an external reference and no bank data.
  Currencies are never summed.
- `TaskPlatformProvider` is an interface; `MockTaskPlatformProvider` derives hours, units and a quality score from a
  hash of membership and week, so runs are repeatable. Some weeks return no data and are reported as unavailable, not
  zero. Imports skip weeks already recorded from any source, so there is no double counting.

## Consequences

A real provider only needs `fetch_week`. Late approvals land in the next payout run but keep their own work week.
