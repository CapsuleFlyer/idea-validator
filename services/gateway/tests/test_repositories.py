"""One contract, two implementations: the in-memory repo and the SQL repo (SQLite here, Postgres in the cluster)
must behave the same, so a service never cares which it has."""

from __future__ import annotations

import pytest
from gateway.repositories import MemoryRepo
from idv_common.schemas import StudentProfile


def make_sql():
    pytest.importorskip("sqlalchemy")
    from gateway.sqlrepo import SqlRepo

    repo = SqlRepo("sqlite://")
    repo.create_tables()
    return repo


@pytest.fixture(params=["memory", "sql"])
def repo(request):
    return MemoryRepo() if request.param == "memory" else make_sql()


def result(verdict="GO", score=72.0, dims=(("demand_pain", 4.0), ("competition", 3.0))):
    return {"verdict": {"verdict": verdict, "score": score, "confidence": 0.8, "stability": "STABLE",
                        "scores": [{"dimension": d, "score": s, "confidence": 0.7} for d, s in dims]},
            "scores": [{"dimension": d, "score": s, "confidence": 0.7, "evidence_ids": ["e1"]} for d, s in dims],
            "evidence": [], "inputs": {"scores": [], "gates": {}, "profile": {}}}


def save(repo, idea_id="run_1", uid="u1", version=1, res=None, changes=None):
    repo.save_version(idea_id, uid, version=version, title="SlideCards", description="turns slides into flashcards",
                      source="own", niche=None, changes=changes, result=res or result())


def test_users_are_unique_by_email(repo):
    u = repo.create_user("a@b.co", "hash")
    assert u and u["id"].startswith("u_")
    assert repo.create_user("a@b.co", "other") is None
    assert repo.user_by_email("a@b.co")["hash"] == "hash"
    assert repo.user_by_email("nobody@b.co") is None


def test_profile_version_goes_up_on_every_save(repo):
    assert repo.get_profile("u1") is None
    assert repo.save_profile("u1", StudentProfile(skills=["python"])) == 1
    assert repo.save_profile("u1", StudentProfile(skills=["python", "react"])) == 2
    profile, version = repo.get_profile("u1")
    assert version == 2 and profile.skills == ["python", "react"] and profile.user_id == "u1"


def test_run_lifecycle(repo):
    repo.create_run("r1", "u1", "validate", payload={"idea": {"title": "x"}})
    run = repo.get_run("r1")
    assert run["status"] == "queued" and run["payload"] == {"idea": {"title": "x"}} and run["cached"] is False
    repo.complete_run("r1", "done", result={"verdict": {"verdict": "GO"}})
    run = repo.get_run("r1")
    assert run["status"] == "done" and run["result"]["verdict"]["verdict"] == "GO" and run["finished_at"]
    assert [r["run_id"] for r in repo.list_runs("u1")] == ["r1"] and repo.list_runs("u2") == []
    assert repo.get_run("missing") is None


def test_versions_history_and_idempotent_save(repo):
    save(repo)
    save(repo)                                          # saving the same version again must not duplicate it
    save(repo, version=2, res=result("PIVOT", 60.0), changes={"demand_pain": 5})
    versions = repo.list_versions("run_1")
    assert [v["version"] for v in versions] == [1, 2]
    assert versions[1]["changes"] == {"demand_pain": 5} and versions[1]["verdict"] == "PIVOT"
    assert "result" not in versions[0]
    idea = repo.get_idea("run_1")
    assert idea["latest_version"] == 2 and idea["user_id"] == "u1"
    listed = repo.list_ideas("u1")
    assert len(listed) == 1 and listed[0]["verdict"] == "PIVOT" and listed[0]["latest_version"] == 2
    assert repo.list_ideas("u2") == [] and repo.get_idea("nope") is None


def test_get_version_returns_the_full_result(repo):
    save(repo)
    v = repo.get_version("run_1", 1)
    assert v["verdict"] == "GO" and v["result"]["scores"][0]["dimension"] == "demand_pain"
    assert repo.get_version("run_1", 9) is None


def test_approvals_and_conversation(repo):
    repo.add_approval("r1", "deep search", "approved")
    repo.add_approval("r1", "deep search", "declined")
    assert [a["decision"] for a in repo.list_approvals("r1")] == ["approved", "declined"]
    assert repo.add_turn("r1", "Who is the customer?") == 0
    assert repo.add_turn("r1", "What platform?") == 1
    assert repo.answer_turn("r1", 0, "students") is True
    assert repo.answer_turn("r1", 0, "again") is False       # a question is answered once
    assert repo.answer_turn("r1", 5, "x") is False
    assert repo.list_turns("r1") == [{"idx": 0, "question": "Who is the customer?", "answer": "students"},
                                     {"idx": 1, "question": "What platform?", "answer": None}]


def test_ping(repo):
    assert repo.ping() is True
