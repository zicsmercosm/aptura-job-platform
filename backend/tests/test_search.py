"""PR #5: relevance search over visible jobs (synonyms, typo tolerance, weighted ranking, visibility first)."""
from tests.conftest import make_expert

API = "/api/v1"


def _job(ops, title, domain=None, skills=(), summary="", visibility="public", description=""):
    j = ops.ok("POST", f"{API}/ops/jobs", 201, json={"job_type": "evergreen", "title": title, "domain": domain,
                                                      "skills": list(skills), "summary": summary, "visibility": visibility,
                                                      "description": description})
    ops.ok("POST", f"{API}/ops/jobs/{j['id']}/publish")
    return j


def titles(client, q):
    return [j["title"] for j in client.ok("GET", f"{API}/jobs", params={"q": q})]


def test_synonyms_typos_ranking_and_visibility(ops):
    _job(ops, "Lawyers: contract review", "Law", ["Contract law"])
    _job(ops, "Software Engineers: AI code evaluation", "Software engineering", ["Python"])
    _job(ops, "Physicians: medical AI evaluation", "Medicine", ["Clinical medicine"])
    _job(ops, "Presentation design specialists", "Design", ["Slides"], summary="Build client decks")
    _job(ops, "Clinical trial data analyst", "Data", ["SQL"], description="Some medical background helps")
    _job(ops, "Secret legal counsel role", "Law", ["Litigation"], visibility="invite_only")
    _job(ops, "Internal legal ops", "Law", visibility="internal")
    e = make_expert()
    assert titles(e, "legal") == ["Lawyers: contract review"]  # invite-only and internal jobs never appear
    assert titles(e, "developer") == ["Software Engineers: AI code evaluation"]
    found = titles(e, "doctor")
    assert found[0] == "Physicians: medical AI evaluation" and "Clinical trial data analyst" in found
    assert titles(e, "PowerPoint") == ["Presentation design specialists"]
    assert titles(e, "lawer") == ["Lawyers: contract review"]  # typo
    assert titles(e, "devloper") == ["Software Engineers: AI code evaluation"]
    terms = e.ok("GET", f"{API}/jobs/search-terms", params={"q": "lawer"})
    assert terms["corrections"] == {"lawer": "lawyer"} and "law" in terms["groups"][0]
    # A guest can't see the invite-only job either, and its words don't leak through corrections.
    guest_terms = make_expert("g@test.dev").ok("GET", f"{API}/jobs/search-terms", params={"q": "litigatoin"})
    assert guest_terms["corrections"].get("litigatoin") in (None, "litigation")  # vocabulary word, not the hidden job's text
    assert titles(e, "zzzz-nothing") == []


def test_search_terms_hide_invisible_jobs_and_cover_every_field(ops):
    """Anonymous search-terms never correct towards words that only an invite-only job contains; visible text
    (including descriptions) still corrects; dotted names and non-Latin scripts are searchable."""
    from tests.conftest import Api

    _job(ops, "Zephyrology review panel", visibility="invite_only")
    _job(ops, "Node specialists", skills=["node.js"], description="Quixotically thorough reviews")
    _job(ops, "Chinese reviewers", summary="翻译 质量 审核")
    guest = Api()
    hidden = guest.ok("GET", f"{API}/jobs/search-terms", params={"q": "zephyrolgy"})
    assert hidden["corrections"] == {}  # not in the vocabulary, only in the hidden job
    visible = guest.ok("GET", f"{API}/jobs/search-terms", params={"q": "quixoticaly"})
    assert visible["corrections"] == {"quixoticaly": "quixotically"}  # description words are in the corpus
    e = make_expert("search-e@test.dev")
    assert titles(e, "node.js") == ["Node specialists"]
    assert titles(e, "翻译") == ["Chinese reviewers"]
