"""PR 6: ranking presets, custom weights, filters, sorting, pagination and comparison. The ranking stays deterministic:
fit is over known features only, unknown stays unknown, and mandatory requirements are guards, never weights."""
from datetime import timedelta

import pytest
from sqlalchemy import select

from app.core import clock
from app.core.db import SessionLocal
from app.modules.assessments.models import AssessmentAttempt
from tests.conftest import make_expert
from tests.test_journey import answer_quiz, profile_body, setup_job
from tests.test_project_scope import login, make_ops
from tests.test_workforce import NEXT, WED, ready_expert

API = "/api/v1"


def person(ops, email, name, ready=False, **profile):
    if ready:
        e, eid = ready_expert(ops, email, name)
        if profile:
            e.ok("PUT", f"{API}/me/profile", json=profile_body(name=name, phone="+44 7700 900999", **profile))
        return e, eid
    e = make_expert(email, name)
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name=name, phone=f"+44 7700 8{abs(hash(email)) % 100000:05d}", **profile))
    return e, e.ok("GET", f"{API}/auth/me")["expert_id"]


@pytest.fixture
def pool(ops):
    clock.set_now(WED)
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={
        "name": "Ranking project", "capacity": 5, "mandatory_skills": ["Python"], "preferred_skills": ["SQL"],
        "domains": ["Software engineering"], "min_years_experience": 5})
    alice = person(ops, "alice@test.dev", "Alice Senior", ready=True, years_experience=12)
    bob = person(ops, "bob@test.dev", "Bob Junior", years_experience=6,
                 skills=[{"name": "Python", "evidence": "Scripts"}])
    cara = person(ops, "cara@test.dev", "Cara Clinical", years_experience=9,
                  skills=[{"name": "Clinical medicine", "evidence": "GP"}], domains=[{"name": "Medicine", "evidence": "GP"}])
    dan = person(ops, "dan@test.dev", "Dan Unknown", years_experience=None,
                 skills=[{"name": "Python", "evidence": "Django"}, {"name": "SQL", "evidence": "Postgres"}])
    alice[0].ok("PUT", f"{API}/me/availability/{NEXT}", json={"hours": 30})
    yield {"p": p, "alice": alice[1], "bob": bob[1], "cara": cara[1], "dan": dan[1]}
    clock.set_now(None)


def get(ops, p, **q):
    qs = "&".join(f"{k}={v}" for k, v in q.items())
    return ops.ok("GET", f"{API}/ops/projects/{p['id']}/matches?{qs}")


def names(out):
    return [r["name"] for r in out["results"]]


def test_default_ranking_guards_and_unknowns(ops, pool):
    out = get(ops, pool["p"])
    assert out["preset"] == "balanced" and out["total"] == 4 and out["policy_version"] == "match-v3"
    assert set(out["presets"]) == {"balanced", "skills_first", "quality_first", "experience_first"}
    # Guards first: the ineligible expert ranks last whatever their fit.
    assert names(out)[-1] == "Cara Clinical"
    cara = out["results"][-1]
    assert cara["eligibility"] == "ineligible"
    dan = next(r for r in out["results"] if r["name"] == "Dan Unknown")
    # Unknown experience stays unknown (None) and lowers coverage instead of counting as zero.
    assert dan["features"]["experience"] is None and dan["coverage"] < 1
    assert any("Not enough data" in x["text"] for x in dan["reasons"])
    alice = next(r for r in out["results"] if r["name"] == "Alice Senior")
    assert alice["availability"]["confirmed"] and alice["availability"]["spare_minutes"] == 30 * 60


def test_presets_and_custom_weights_change_order_not_guards(ops, pool):
    exp = get(ops, pool["p"], preset="experience_first")
    assert exp["weights"]["experience"] == 35
    custom = get(ops, pool["p"], w_skills=0, w_domain=0, w_assessments=0, w_experience=100, w_past_performance=0)
    assert custom["preset"] == "custom"
    eligible = [r for r in custom["results"] if r["eligibility"] != "ineligible"]
    # Only experience counts: Dan has none known, so his fit is unknown and coverage 0.
    dan = next(r for r in eligible if r["name"] == "Dan Unknown")
    assert dan["fit"] is None and dan["coverage"] == 0
    assert custom["results"][-1]["name"] == "Cara Clinical"  # still guarded last
    for bad in ({"w_skills": -1}, {"w_skills": 101}, {"w_skills": 0}, {"w_skills": "x"}):
        q = "&".join(f"{k}={v}" for k, v in bad.items())
        assert ops.get(f"{API}/ops/projects/{pool['p']['id']}/matches?{q}").status_code == 422
    assert ops.get(f"{API}/ops/projects/{pool['p']['id']}/matches?preset=magic").status_code == 422


def test_filters_sorting_and_pagination(ops, pool):
    p = pool["p"]
    assert names(get(ops, p, eligibility="ineligible")) == ["Cara Clinical"]
    assert names(get(ops, p, ready_only="true")) == ["Alice Senior"]
    assert set(names(get(ops, p, skills="Python,SQL"))) == {"Alice Senior", "Dan Unknown"}
    assert names(get(ops, p, availability_confirmed="true")) == ["Alice Senior"]
    assert names(get(ops, p, min_spare_hours=31)) == []
    assert names(get(ops, p, min_spare_hours=20)) == ["Alice Senior"]
    assert all(r["coverage"] >= 0.9 for r in get(ops, p, min_coverage=0.9)["results"])
    assert names(get(ops, p, sort="name", order="asc")) == ["Alice Senior", "Bob Junior", "Cara Clinical", "Dan Unknown"]
    # Unknown values sort last in both directions.
    assert names(get(ops, p, sort="experience", order="asc"))[-1] == "Dan Unknown"
    assert names(get(ops, p, sort="experience", order="desc"))[-1] == "Dan Unknown"
    pages = [get(ops, p, sort="name", order="asc", page=i, page_size=3) for i in (1, 2)]
    assert pages[0]["pages"] == 2 and pages[0]["total"] == 4
    assert names(pages[0]) + names(pages[1]) == ["Alice Senior", "Bob Junior", "Cara Clinical", "Dan Unknown"]
    assert ops.get(f"{API}/ops/projects/{p['id']}/matches?sort=salary").status_code == 422
    assert ops.get(f"{API}/ops/projects/{p['id']}/matches?eligibility=maybe").status_code == 422


def test_compare_side_by_side_and_scope(ops, pool):
    p = pool["p"]
    out = ops.ok("GET", f"{API}/ops/projects/{p['id']}/compare?expert_ids={pool['alice']},{pool['dan']}")
    assert [e["name"] for e in out["experts"]] == ["Alice Senior", "Dan Unknown"]
    assert set(out["experts"][0]) >= {"fit", "coverage", "features", "reasons", "qualifications", "availability", "readiness"}
    assert "email" not in str(out) and "phone" not in str(out)
    assert ops.get(f"{API}/ops/projects/{p['id']}/compare?expert_ids={pool['alice']}").status_code == 422
    five = ",".join([pool["alice"], pool["bob"], pool["cara"], pool["dan"], pool["alice"].replace(pool["alice"][-1], "0")])
    assert ops.get(f"{API}/ops/projects/{p['id']}/compare?expert_ids={five}").status_code in (404, 422)
    make_ops("x@ops.dev", "Unassigned")
    x = login("x@ops.dev")
    assert x.get(f"{API}/ops/projects/{p['id']}/matches").status_code == 404
    assert x.get(f"{API}/ops/projects/{p['id']}/compare?expert_ids={pool['alice']},{pool['dan']}").status_code == 404


def test_expired_qualifications_count_as_missing(ops):
    clock.set_now(WED)
    quiz, job = setup_job(ops)
    e = make_expert("q@test.dev", "Quinn Qualified")
    e.ok("PUT", f"{API}/me/profile", json=profile_body(name="Quinn Qualified"))
    app = e.ok("POST", f"{API}/jobs/{job['id']}/apply", 201, json={})
    assert answer_quiz(e, app["steps"][0]["requirement_id"])["status"] == "passed"
    p = ops.ok("POST", f"{API}/ops/projects", 201, json={"name": "Quiz project", "capacity": 2, "mandatory_skills": ["Python"],
                                                          "assessment_version_ids": [quiz["latest"]["id"]]})
    row = get(ops, p)["results"][0]
    assert row["features"]["assessments"] == 100
    assert get(ops, p, qualified="true")["total"] == 1
    with SessionLocal() as db:
        a = db.scalar(select(AssessmentAttempt).where(AssessmentAttempt.status == "passed"))
        a.valid_until = clock.now() - timedelta(days=1)
        db.commit()
    row = get(ops, p)["results"][0]
    assert row["features"]["assessments"] is None  # an expired pass is not evidence
    assert get(ops, p, qualified="true")["total"] == 0
    clock.set_now(None)
