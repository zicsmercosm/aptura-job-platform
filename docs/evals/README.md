# CV extraction evaluation results

Harness: `backend/evals/cv_extraction.py` (17 synthetic CVs with hand-checked gold in `backend/seed/personas.py`).
Raw per-run JSON goes to `backend/evals/results/` (git-ignored); summaries worth keeping are copied here.

| Run | Provider / model | Status |
|---|---|---|
| Harness check | fixture | Passes (1.0 on every metric by construction; says nothing about model quality) |
| Live | OpenRouter / `anthropic/claude-haiku-5.5` | **Not run yet.** The build environment cannot reach openrouter.ai (egress proxy refuses it) and no key was available there. It will be run on a machine with the key in `.env`. |

No live numbers are reported until a live run has actually happened.
