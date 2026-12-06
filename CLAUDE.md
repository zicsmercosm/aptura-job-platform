# Notes for coding agents

- Read [docs/INVARIANTS.md](docs/INVARIANTS.md) before changing assessments, proposals or integrity. Its rules are tested
  in `backend/tests/test_invariants.py`; change the tests only together with that document.
- Compliance safeguards (policy hierarchy, declarations, permitted tools, sensitive data, independent work, onboarding
  and staffing checks) are evaluated only in `backend/app/modules/compliance/policy.py`; do not add ad-hoc checks
  elsewhere. Workflow eligibility (proposal quotas, open limits, role qualifications) stays in its module and reports
  through the same `Finding` shape.
- Migrations are additive and reversible. Never commit API keys, real candidate data or meeting material.
- Backend tests: `cd backend && .venv/bin/python -m pytest -q`. Web: `cd apps/web && npm run lint`.
