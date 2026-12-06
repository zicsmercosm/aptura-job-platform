"""CV extraction eval: scores the configured AI provider against hand-labelled gold for the synthetic CVs.

    AI_PROVIDER=bedrock python -m evals.cv_extraction      # measure the live model (costs a few cents)
    python -m evals.cv_extraction                          # fixture mode: checks the harness (scores 1.0 by construction)

Metrics per CV, then averaged:
- skill precision / recall / F1 on canonical names (via the same normalisation the app uses)
- domain recall, years-of-experience exact match, employment-count match
- evidence support rate: share of extracted skills whose evidence quote is actually in the CV (hallucination guard)
Writes evals/results/cv_extraction-<provider>.json for comparison across prompts and models."""
import json
import sys
import time
from pathlib import Path

from app.core.config import get_settings
from app.integrations.ai import get_ai
from app.modules.experts.cv import DOCX, PDF, _norm, evidence_supported, extract_text
from seed.personas import PERSONAS, extraction

SAMPLES = Path(__file__).resolve().parents[1] / "seed" / "samples" / "cvs"
OUT = Path(__file__).resolve().parent / "results"


def _names(items) -> set[str]:
    return {_norm(i["name"] if isinstance(i, dict) else i.name) for i in items}


def score(gold: dict, got, text_norm: str) -> dict:
    gs, ps = _names(gold["profile"]["skills"]), _names(got.profile.skills)
    tp = len(gs & ps)
    precision = tp / len(ps) if ps else 0.0
    recall = tp / len(gs) if gs else 1.0
    gd, pd = _names(gold["profile"]["domains"]), _names(got.profile.domains)
    supported = [evidence_supported(s.evidence, text_norm) for s in got.profile.skills]
    return {
        "skill_precision": round(precision, 3), "skill_recall": round(recall, 3),
        "skill_f1": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
        "domain_recall": round(len(gd & pd) / len(gd), 3) if gd else 1.0,
        "years_exact": float(got.profile.years_experience == gold["profile"]["years_experience"]),
        "employment_count": float(len(got.profile.employment) == len(gold["profile"]["employment"])),
        "evidence_supported": round(sum(supported) / len(supported), 3) if supported else 1.0,
        "missed_skills": sorted(gs - ps), "extra_skills": sorted(ps - gs),
    }


def main() -> int:
    ai = get_ai()
    provider = get_settings().ai_provider
    rows = []
    for p in PERSONAS:
        fmt = p.get("fmt", "pdf")
        f = SAMPLES / p.get("sample", f"{p['key']}.{fmt}")
        text = extract_text(f.read_bytes(), DOCX if fmt == "docx" else PDF)
        t0 = time.time()
        res = ai.extract_cv(text)
        ms = round(1000 * (time.time() - t0))
        if res is None:
            rows.append({"cv": f.name, "error": "no extraction"})
            continue
        rows.append({"cv": f.name, "latency_ms": ms, "model": res.model_id, **score(extraction(p), res.output, _norm(text))})
    ok = [r for r in rows if "error" not in r]
    metrics = ["skill_precision", "skill_recall", "skill_f1", "domain_recall", "years_exact", "employment_count", "evidence_supported"]
    summary = {m: round(sum(r[m] for r in ok) / len(ok), 3) for m in metrics} if ok else {}
    summary.update(cvs=len(rows), failures=len(rows) - len(ok), provider=provider)
    print(f"{'CV':28} {'F1':>5} {'P':>5} {'R':>5} {'dom':>5} {'yrs':>4} {'evid':>5}")
    for r in rows:
        if "error" in r:
            print(f"{r['cv']:28} {r['error']}")
        else:
            print(f"{r['cv']:28} {r['skill_f1']:5.2f} {r['skill_precision']:5.2f} {r['skill_recall']:5.2f} {r['domain_recall']:5.2f} {r['years_exact']:4.0f} {r['evidence_supported']:5.2f}")
    print("\nSummary:", json.dumps(summary))
    OUT.mkdir(exist_ok=True)
    (OUT / f"cv_extraction-{provider}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    # Gate used in CI when running against a live model
    return 0 if summary["failures"] == 0 and summary.get("skill_f1", 0) >= 0.8 and summary.get("evidence_supported", 0) >= 0.95 else 1


if __name__ == "__main__":
    sys.exit(main())
