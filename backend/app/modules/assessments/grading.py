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


def rubric_score(rubric: list[dict], criteria_scores: list[dict]) -> int:
    """Weighted average of criterion scores (0-100). Computed by us, not by the model."""
    by_name = {c["criterion"].strip().lower(): c["score"] for c in criteria_scores}
    total_w = sum(r.get("weight", 1) for r in rubric) or 1
    acc = sum(r.get("weight", 1) * by_name.get(r["criterion"].strip().lower(), 0) for r in rubric)
    return round(acc / total_w)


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
