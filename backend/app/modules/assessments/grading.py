"""Pure scoring functions: deterministic quiz scoring and rubric aggregation. No I/O."""

QUIZ_TYPES = {"mcq", "multi_select"}
WRITTEN_TYPES = {"short_text", "long_text"}
NUMERIC_TYPES = {"numeric"}
# Graded by a person only: linked content is never fetched and uploaded work is never sent to a model.
MANUAL_TYPES = {"url", "file"}
DETERMINISTIC_TYPES = QUIZ_TYPES | NUMERIC_TYPES


def score_numeric_question(q: dict, answer) -> dict:
    points = q.get("points", 1)
    try:
        value = float(answer)
        ok = abs(value - float(q["correct_value"])) <= float(q.get("tolerance") or 0)
    except (TypeError, ValueError):
        ok = False
    return {"question_id": q["id"], "type": q["type"], "points": points, "earned": points if ok else 0, "correct": ok}


def score_quiz_question(q: dict, answer) -> dict:
    points = q.get("points", 1)
    correct = set(q.get("correct", []))
    selected = set(answer if isinstance(answer, list) else ([answer] if answer else []))
    ok = bool(selected) and selected == correct
    return {"question_id": q["id"], "type": q["type"], "points": points, "earned": points if ok else 0, "correct": ok}


def _crit_key(name: str) -> str:
    return " ".join(name.casefold().split())


def match_criteria(rubric: list[dict], criteria_scores: list[dict]) -> list[int | None]:
    """Score per rubric criterion, in rubric order (None when the model did not score it). Models sometimes echo the
    guidance after the name ("Clarity: plain explanation"), so a name followed by a separator also matches."""
    given = [(_crit_key(c.get("criterion", "")), c.get("score")) for c in criteria_scores]
    rubric_keys = {_crit_key(r["criterion"]) for r in rubric}  # a name that is itself a criterion never matches another
    out = []
    for r in rubric:
        key = _crit_key(r["criterion"])
        hit = next((sc for k, sc in given if k == key), None)
        if hit is None:
            hit = next((sc for k, sc in given if k not in rubric_keys and k.startswith(key) and k[len(key):len(key) + 2].lstrip()[:1] in (":", "-", "(", "—", "–")), None)
        out.append(hit)
    return out


def rubric_score(rubric: list[dict], criteria_scores: list[dict]) -> int | None:
    """Weighted average of criterion scores (0-100), computed by us, not by the model. None if any rubric criterion
    was not scored: a missing criterion is never counted as zero."""
    scores = match_criteria(rubric, criteria_scores)
    if any(sc is None for sc in scores):
        return None
    total_w = sum(r.get("weight", 1) for r in rubric) or 1
    return round(sum(r.get("weight", 1) * sc for r, sc in zip(rubric, scores, strict=True)) / total_w)


def total_percent(breakdown: list[dict]) -> int:
    total = sum(b["points"] for b in breakdown) or 1
    earned = sum(b["earned"] or 0 for b in breakdown)
    return round(100 * earned / total)


def candidate_questions(questions: list[dict]) -> list[dict]:
    """Strip answer keys and grading guidance before sending questions to candidates."""
    safe = []
    for q in questions:
        item = {k: q[k] for k in ("id", "type", "prompt", "points") if k in q}
        item["required"] = bool(q.get("required"))
        if q["type"] == "file":
            item["allowed_types"] = q.get("allowed_types") or []
        if q["type"] in QUIZ_TYPES:
            item["options"] = q.get("options", [])
        if q["type"] in WRITTEN_TYPES:
            item["criteria"] = [r["criterion"] for r in q.get("rubric", [])]
            item["max_words"] = q.get("max_words")
        safe.append(item)
    return safe
