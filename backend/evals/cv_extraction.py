"""CV extraction eval: scores the configured LLM against hand-labelled gold for the 17 synthetic CVs
(or, with --holdout, five unseen CVs in evals/holdout.py, one per domain).

    LLM_PROVIDER=openrouter OPENROUTER_API_KEY=... python -m evals.cv_extraction   # live model via OpenRouter
    LLM_PROVIDER=bedrock python -m evals.cv_extraction                             # live model via Bedrock
    python -m evals.cv_extraction                                                  # fixture: checks the harness only

Per CV, then aggregated:
- skills: precision / recall / F1 on canonical names (CV wording mapped through the same skill catalogue and
  aliases the app uses, so "Postgres" counts as SQL)
- evidence support: share of extracted skills and domains whose quote passes the app's full-quote check
- structured output validity: share of calls that returned schema-valid output (invalid JSON, wrong shape and
  truncation count as invalid; transport/config errors are reported separately)
- domains: precision / recall using the ranking's containment rule; years of experience exact and within 1 year, scored
  on the profile the app stores (model value, else derived from the extracted employment dates; the source is recorded)
- latency (p50/p95/max), tokens, and cost as reported by the provider (OpenRouter returns it per call)
- representative failures: missed and extra skills, unsupported quotes, wrong years, errors
Writes evals/results/cv_extraction-<provider>-<model>.json (git-ignored). Never prints CV text beyond short quotes."""
import json
import re
import statistics
import sys
import time
from pathlib import Path

from app.core.config import get_settings
from app.integrations.ai import get_llm
from app.integrations.ai.base import AIOutputError
from app.modules.experts.cv import DOCX, PDF, _norm, evidence_supported, extract_text, finalize_profile
from evals.holdout import HOLDOUT
from seed.personas import PERSONAS, SKILLS, cv_text, extraction

SAMPLES = Path(__file__).resolve().parents[1] / "seed" / "samples" / "cvs"
OUT = Path(__file__).resolve().parent / "results"

_ALIASES = {_norm(a): _norm(name) for name, aliases in SKILLS for a in [name, *aliases]}


def canon_skill(name: str) -> str:
    n = _norm(name)
    return _ALIASES.get(n, n)


def _domain_match(a: str, b: str) -> bool:
    return a in b or b in a


def score(gold: dict, got, text_norm: str) -> dict:
    gs = {canon_skill(s["name"]) for s in gold["profile"]["skills"]}
    ps = {canon_skill(s.name) for s in got.profile.skills}
    tp = len(gs & ps)
    precision = tp / len(ps) if ps else 0.0
    recall = tp / len(gs) if gs else 1.0
    gd = [_norm(d["name"]) for d in gold["profile"]["domains"]]
    pd = [_norm(d.name) for d in got.profile.domains]
    d_recall = sum(any(_domain_match(g, p) for p in pd) for g in gd) / len(gd) if gd else 1.0
    d_precision = sum(any(_domain_match(p, g) for g in gd) for p in pd) / len(pd) if pd else (1.0 if not gd else 0.0)
    items = [*got.profile.skills, *got.profile.domains]
    unsupported = [i for i in items if not evidence_supported(i.evidence, text_norm)]
    # Years are scored on the profile the app would store (model value, else derived from the employment dates).
    stored = finalize_profile(got.profile.model_dump(), text_norm)
    gold_years, years = gold["profile"]["years_experience"], stored["years_experience"]
    return {
        "skill_precision": round(precision, 3), "skill_recall": round(recall, 3),
        "skill_f1": round(2 * precision * recall / (precision + recall), 3) if precision + recall else 0.0,
        "domain_precision": round(d_precision, 3), "domain_recall": round(d_recall, 3),
        "years_exact": float(years == gold_years),
        "years_within_1": float(years is not None and gold_years is not None and abs(years - gold_years) <= 1),
        "evidence_supported": round(1 - len(unsupported) / len(items), 3) if items else 1.0,
        "gold_years": gold_years, "got_years": years, "model_years": got.profile.years_experience,
        "years_source": stored.get("years_experience_source", "model" if years is not None else None),
        "gold_domains": sorted(gd), "got_domains": sorted(pd),
        "missed_skills": sorted(gs - ps), "extra_skills": sorted(ps - gs),
        "unsupported_quotes": [f"{i.name}: {i.evidence[:80]}" for i in unsupported][:5],
    }


def _pct(values: list[float], q: float) -> float | None:
    if not values:
        return None
    values = sorted(values)
    return values[min(len(values) - 1, round(q * (len(values) - 1)))]


def main() -> int:
    s = get_settings()
    llm = get_llm()
    provider, model = s.resolved_llm_provider, s.resolved_cv_parser_model
    rows = []
    holdout = "--holdout" in sys.argv
    for p in (HOLDOUT if holdout else PERSONAS):
        if holdout:  # no files: the holdout CVs are scored on their text only
            f, text = Path(f"{p['key']}.txt"), cv_text(p)
        else:
            fmt = p.get("fmt", "pdf")
            f = SAMPLES / p.get("sample", f"{p['key']}.{fmt}")
            text = extract_text(f.read_bytes(), DOCX if fmt == "docx" else PDF)
        t0 = time.monotonic()
        try:
            res = llm.extract_cv(text)
        except AIOutputError as exc:  # billed but rejected: keep its latency, tokens and cost
            u = exc.usage or {}
            rows.append({"cv": f.name, "valid": False, "error": f"invalid output: {exc}", "latency_ms": round(1000 * (time.monotonic() - t0)),
                         "prompt_tokens": u.get("prompt_tokens"), "completion_tokens": u.get("completion_tokens"), "cost_usd": u.get("cost_usd")})
            continue
        except Exception as exc:  # noqa: BLE001 - transport/config errors are reported, not scored as model quality
            rows.append({"cv": f.name, "valid": None, "error": f"{type(exc).__name__}: {exc}"})
            continue
        ms = round(1000 * (time.monotonic() - t0))
        if res is None:
            rows.append({"cv": f.name, "valid": None, "error": "no extraction (fixture has no gold for this CV)"})
            continue
        u = res.usage or {}
        rows.append({"cv": f.name, "valid": True, "latency_ms": u.get("latency_ms", ms), "model": res.model_id,
                     "upstream": u.get("upstream"), "prompt_tokens": u.get("prompt_tokens"),
                     "completion_tokens": u.get("completion_tokens"), "cost_usd": u.get("cost_usd"),
                     **score(extraction(p), res.output, _norm(text))})

    ok = [r for r in rows if r.get("valid") is True]
    called = [r for r in rows if r.get("valid") is not None]
    metrics = ["skill_precision", "skill_recall", "skill_f1", "domain_precision", "domain_recall", "years_exact",
               "years_within_1", "evidence_supported"]
    summary: dict = {m: round(sum(r[m] for r in ok) / len(ok), 3) for m in metrics} if ok else {}
    lat = [r["latency_ms"] for r in rows if r.get("latency_ms") is not None]  # includes invalid-output calls
    costs = [r["cost_usd"] for r in rows if r.get("cost_usd") is not None]  # every billed call, valid or not
    summary.update(
        provider=provider, model=model, cvs=len(rows), scored=len(ok),
        structured_output_validity=round(len(ok) / len(called), 3) if called else None,
        errors=len(rows) - len(called),
        latency_ms={"p50": _pct(lat, 0.5), "p95": _pct(lat, 0.95), "max": max(lat) if lat else None},
        prompt_tokens=sum(r.get("prompt_tokens") or 0 for r in rows),
        completion_tokens=sum(r.get("completion_tokens") or 0 for r in rows),
        cost_usd_reported=round(sum(costs), 6) if costs else None,
        cost_usd_per_cv=round(statistics.mean(costs), 6) if costs else None,
    )
    failures = []
    for r in rows:
        if r.get("error"):
            failures.append({"cv": r["cv"], "error": r["error"][:200]})
        elif r["missed_skills"] or r["extra_skills"] or r["unsupported_quotes"] or not r["years_exact"] or r["domain_recall"] < 1:
            failures.append({k: r[k] for k in ("cv", "missed_skills", "extra_skills", "unsupported_quotes", "gold_years", "got_years",
                                               "model_years", "gold_domains", "got_domains")})
    summary["failure_examples"] = failures[:8]

    print(f"{'CV':28} {'F1':>5} {'P':>5} {'R':>5} {'domR':>5} {'yrs':>4} {'evid':>5} {'ms':>6}")
    for r in rows:
        if r.get("error"):
            print(f"{r['cv']:28} {r['error'][:90]}")
        else:
            print(f"{r['cv']:28} {r['skill_f1']:5.2f} {r['skill_precision']:5.2f} {r['skill_recall']:5.2f} {r['domain_recall']:5.2f} "
                  f"{r['years_exact']:4.0f} {r['evidence_supported']:5.2f} {r['latency_ms']:6}")
    print("\nSummary:", json.dumps({k: v for k, v in summary.items() if k != "failure_examples"}, indent=2))
    OUT.mkdir(exist_ok=True)
    slug = re.sub(r"[^a-z0-9.]+", "-", f"{provider}-{model}".lower()) + ("-holdout" if holdout else "")
    (OUT / f"cv_extraction-{slug}.json").write_text(json.dumps({"summary": summary, "rows": rows}, indent=2))
    gate = (summary["errors"] == 0 and summary["structured_output_validity"] == 1.0
            and summary.get("skill_f1", 0) >= 0.8 and summary.get("evidence_supported", 0) >= 0.95)
    return 0 if gate else 1


if __name__ == "__main__":
    sys.exit(main())
