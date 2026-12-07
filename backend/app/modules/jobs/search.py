"""Relevance-based job search: PostgreSQL full-text search over weighted fields, a normalised domain vocabulary with
synonyms, and typo tolerance for words in that vocabulary or in the visible jobs.

- Visibility is applied in the same query (sourcing.access.visible_clause), before ranking, counting or suggestions,
  so invite-only and internal jobs never influence what a viewer sees.
- No model call: searching is free and fast on every keystroke (the UI still debounces). If full-text search finds
  nothing, a plain substring match is the fallback.
- Weights: A = title, domain and skills; B = summary and requirements; C = description and structured details."""
import difflib
import re

from sqlalchemy import Select, String, cast, func, literal_column, or_
from sqlalchemy.orm import Session

from app.modules.jobs.models import Job

# canonical concept -> words that should find it. A query word matching any entry expands to the whole group.
VOCABULARY: dict[str, tuple[str, ...]] = {
    "law": ("legal", "law", "lawyer", "lawyers", "attorney", "solicitor", "barrister", "paralegal", "counsel", "contract",
            "contracts", "litigation", "compliance"),
    "software": ("developer", "developers", "software", "engineer", "engineers", "engineering", "programmer", "programming",
                 "coder", "coding", "code", "python", "javascript", "typescript", "backend", "frontend", "fullstack"),
    "medicine": ("doctor", "doctors", "physician", "physicians", "medicine", "medical", "clinical", "clinician", "clinicians",
                 "healthcare", "health", "nurse", "nursing", "gp", "surgeon"),
    "presentation": ("powerpoint", "ppt", "presentation", "presentations", "slides", "slide", "deck", "decks", "keynote"),
    "finance": ("finance", "financial", "accounting", "accountant", "accountants", "valuation", "cfa", "aca", "ifrs",
                "analyst", "banking", "investment", "audit"),
    "language": ("translation", "translator", "translators", "linguist", "linguists", "linguistics", "language",
                 "languages", "localisation", "localization", "spanish", "french", "german"),
    "data": ("data", "analytics", "sql", "statistics", "statistician", "scientist", "ml", "machine"),
    "writing": ("writer", "writers", "writing", "editor", "editing", "copywriting", "content", "proofreading"),
    "design": ("designer", "design", "ux", "ui", "graphic", "figma", "visual"),
}
_BY_WORD = {w: concept for concept, words in VOCABULARY.items() for w in words}
# Letters in any script, digits, and the joiners used in technology names (c++, c#, node.js, asp.net).
_TOKEN = re.compile(r"[^\W_](?:[\w+#]|\.(?=\w))*")
STOP = {"and", "or", "the", "a", "an", "for", "in", "of", "to", "with", "job", "jobs", "role", "roles", "remote", "expert", "experts"}


_EN = literal_column("'english'::regconfig")


def _w(letter: str):
    return literal_column(f"'{letter}'::\"char\"")


def _tsv():
    details = func.coalesce(cast(Job.details, String), "")
    skills = func.coalesce(func.array_to_string(Job.skills, " "), "")
    reqs = func.coalesce(func.array_to_string(Job.requirements, " "), "")
    return (func.setweight(func.to_tsvector(_EN, func.coalesce(Job.title, "") + " " + func.coalesce(Job.domain, "") + " " + skills), _w("A"))
            .op("||")(func.setweight(func.to_tsvector(_EN, func.coalesce(Job.summary, "") + " " + reqs), _w("B")))
            .op("||")(func.setweight(func.to_tsvector(_EN, func.coalesce(Job.description, "") + " " + details), _w("C"))))


def _text(title, domain, skills, summary, requirements, description, details) -> str:
    """Every searchable field, as one lower-case string (the same fields _tsv indexes)."""
    import json

    return " ".join([title or "", domain or "", " ".join(skills or []), summary or "", " ".join(requirements or []),
                     description or "", json.dumps(details or {}, ensure_ascii=False)]).lower()


def _corpus_words(db: Session, base: Select) -> set[str]:
    rows = db.execute(base.with_only_columns(Job.title, Job.domain, Job.skills, Job.summary, Job.requirements,
                                             Job.description, Job.details).order_by(None)).all()
    words: set[str] = set()
    for row in rows:
        words |= set(_TOKEN.findall(_text(*row)))
    return {w for w in words if len(w) > 3}


def expand(db: Session, q: str, base: Select) -> dict:
    """Query words -> groups of terms (synonyms and typo corrections). Returned to the UI as 'searched for'."""
    tokens = [t for t in _TOKEN.findall(q.lower()) if t not in STOP][:8]
    known = set(_BY_WORD)
    corpus: set[str] | None = None
    groups, corrections = [], {}
    for t in tokens:
        word = t
        if word not in known and len(word) >= 4:
            if corpus is None:
                corpus = _corpus_words(db, base)
            if word not in corpus:
                close = difflib.get_close_matches(word, sorted(known | corpus), n=1, cutoff=0.8)
                if close:
                    corrections[t] = close[0]
                    word = close[0]
        concept = _BY_WORD.get(word)
        # The original word stays in its group: PostgreSQL's lexemes (stemming, dotted names) may match it even when
        # the plain-word corpus did not, so a correction only ever adds matches.
        groups.append(sorted({t, word} | set(VOCABULARY[concept] if concept else ())))
    return {"tokens": tokens, "groups": groups, "corrections": corrections}


def _tsquery(groups: list[list[str]]):
    """OR of plainto_tsquery per term: PostgreSQL's own parser handles dotted names (node.js), symbols and any script,
    so the query lexemes match what to_tsvector stored. None if no term yields a lexeme."""
    terms = sorted({t for g in groups for t in g if t})
    if not terms:
        return None
    q = func.plainto_tsquery(_EN, terms[0])
    for t in terms[1:]:
        q = q.op("||")(func.plainto_tsquery(_EN, t))
    return q


def search(db: Session, base: Select, q: str) -> tuple[list[Job], dict]:
    """Rank visible jobs (base already filtered) by weighted full-text relevance; substring fallback."""
    info = expand(db, q, base)
    query = _tsquery(info["groups"])
    jobs: list[Job] = []
    if query is not None:
        tsv = _tsv()
        rank = func.ts_rank_cd(tsv, query, 32)
        # Boost jobs that match every query word group, not just one.
        stmt = base.where(tsv.op("@@")(query)).order_by(None).order_by(rank.desc(), Job.published_at.desc().nulls_last())
        jobs = list(db.scalars(stmt).unique())
        if len(info["groups"]) > 1 and jobs:
            def coverage(j: Job) -> int:
                blob = _text(j.title, j.domain, j.skills, j.summary, j.requirements, j.description, j.details)
                return sum(any(t in blob for t in g) for g in info["groups"])
            jobs.sort(key=coverage, reverse=True)  # stable: keeps rank order within equal coverage
    info["fallback"] = False
    if not jobs or info["corrections"]:
        # Substring match on the query as typed: the fallback when full-text search finds nothing, and an addition
        # after a typo correction, so jobs containing the original text are never lost to the correction.
        like = f"%{q.strip()}%"
        extra = list(db.scalars(base.where(or_(Job.title.ilike(like), Job.summary.ilike(like), Job.domain.ilike(like),
                                                  func.array_to_string(Job.skills, " ").ilike(like),
                                                  func.array_to_string(Job.requirements, " ").ilike(like),
                                                  Job.description.ilike(like), cast(Job.details, String).ilike(like)))).unique())
        info["fallback"] = not jobs
        seen = {j.id for j in jobs}
        jobs += [j for j in extra if j.id not in seen]
    return jobs, info
