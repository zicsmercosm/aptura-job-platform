# Notes for coding agents

- Read [docs/INVARIANTS.md](docs/INVARIANTS.md) before changing assessments, proposals or integrity. Its rules are tested
  in `backend/tests/test_invariants.py`; change the tests only together with that document.
- Compliance rules are evaluated only in `backend/app/modules/compliance/policy.py`. Do not add ad-hoc checks elsewhere.
- Migrations are additive and reversible. Never commit API keys, real candidate data or meeting material.
- Backend tests: `cd backend && .venv/bin/python -m pytest -q`. Web: `cd apps/web && npm run lint`.
