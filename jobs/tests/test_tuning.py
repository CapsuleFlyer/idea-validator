"""Tests for the tuning script. The captured rows here are SYNTHETIC (built in code) so the tests need no
network and no model; they prove the procedure, not the real tuning result."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "jobs/evaluation")]

from tune_verdict import bump, cross_validate, overrides, predict, score_config, tune, tune_weights  # noqa: E402
from verdict.config import VerdictConfig  # noqa: E402

DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]


def row(rid: str, human: str, level: float, goal: str = "portfolio", n_sources: int = 5, platforms: int = 2) -> dict:
    """All six dimensions at `level` -> weighted score = 20 * level (weights add to 100)."""
    return {"id": rid, "human": human, "inputs": {
        "profile": {"user_id": "u", "skills": ["python"], "hours_per_week": 10, "weeks_available": 12, "team_size": 2,
                    "compute": "laptop", "goal": goal, "interests": []},
        "gates": {"n_sources": n_sources, "n_platforms": platforms, "estimated_effort_hours": 40, "available_hours": 120,
                  "risk_blocker": None, "duplicate_product": None},
        "scores": [{"dimension": d, "score": level, "confidence": 0.8, "evidence_ids": ["c#0"]} for d in DIMS]}}


def test_predict_uses_the_real_engine():
    assert predict(row("a", "GO", 3.6)["inputs"], VerdictConfig()) == "GO"          # 72 >= T_go 70
    assert predict(row("b", "GO", 3.0)["inputs"], VerdictConfig()) == "PIVOT"       # 60
    assert predict(row("c", "GO", 2.0)["inputs"], VerdictConfig()) == "NO-GO"       # 40
    assert predict(row("d", "GO", 4.5, n_sources=1)["inputs"], VerdictConfig()) == "INSUFFICIENT_EVIDENCE"


def dataset() -> list[dict]:
    rows = [row(f"go{i}", "GO", 4.25) for i in range(4)]               # 85
    rows += [row(f"nogo72_{i}", "NO-GO", 3.6) for i in range(3)]       # 72, humans say NO-GO: the false-GO trap
    rows += [row(f"piv{i}", "PIVOT", 3.0) for i in range(3)]           # 60
    rows += [row(f"no{i}", "NO-GO", 1.75) for i in range(3)]           # 35
    rows += [row(f"thin{i}", "INSUFFICIENT_EVIDENCE", 4.0, n_sources=1) for i in range(2)]
    return rows


def test_tuning_removes_false_go_and_reports_the_change():
    base, rows = VerdictConfig(), dataset()
    before = score_config(rows, base)
    tuned = tune(rows, base)
    after = score_config(rows, tuned)
    assert before["false_go"] == 3 and after["false_go"] == 0
    assert after["agreement"] >= before["agreement"]   # false GOs become PIVOT, never lower agreement here
    assert 72 < tuned.thresholds.T_go <= 85                                    # between the trap and the true GOs
    assert "thresholds" in overrides(tuned, base) and "weights" not in overrides(tuned, base)


def test_tuning_does_not_move_anything_when_the_rules_already_fit():
    base = VerdictConfig()
    rows = [row(f"g{i}", "GO", 4.25) for i in range(3)] + [row(f"n{i}", "NO-GO", 1.75) for i in range(3)]
    assert overrides(tune(rows, base), base) == {}


def test_weights_untouched_for_goals_with_too_few_ideas():
    base = VerdictConfig()
    rows = dataset()                                       # all 'portfolio'
    rows += [row("s1", "GO", 4.25, goal="startup")]        # a single startup idea: below min_items
    out = tune_weights(rows, base, base.model_copy(deep=True))
    assert out.weights["startup"] == base.weights["startup"]
    for w in out.weights.values():
        assert abs(sum(w.values()) - 100) < 1e-9


def test_cross_validation_reports_held_out_numbers():
    cv = cross_validate(dataset(), VerdictConfig(), k=3)
    assert cv["tuned_held_out"]["n"] == len(dataset()) and cv["untuned_held_out"]["n"] == len(dataset())


def test_version_bump():
    assert bump("w1") == "w2" and bump("w9") == "w10" and bump("tuned") == "tuned2"
