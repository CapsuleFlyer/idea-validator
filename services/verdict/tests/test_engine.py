"""Unit tests for M11: every gate, threshold edge, sensitivity check and what-if
(description section 4, M11 'Must have'). The first test reproduces the worked example in
description section 5.4 number for number."""

from __future__ import annotations

import pytest
from idv_common.schemas import (
    DIMENSIONS,
    DimensionScore,
    GateInputs,
    Goal,
    StudentProfile,
    Verdict,
    VerdictRequest,
    WhatIfRequest,
)
from idv_common.schemas import (
    Dimension as D,
)
from verdict.config import DEFAULT_WEIGHTS, VerdictConfig
from verdict.engine import (
    InvalidScores,
    evaluate,
    shift_weight,
    weighted_score,
    what_if,
)

CFG = VerdictConfig()
GOOD_GATES = GateInputs(n_sources=5, n_platforms=3, estimated_effort_hours=100, available_hours=200)


def make(scores: dict[D, float], conf: float = 0.8, goal=Goal.PORTFOLIO, gates=GOOD_GATES,
         **kw) -> VerdictRequest:
    return VerdictRequest(
        scores=[DimensionScore(dimension=d, score=scores[d], confidence=conf,
                               evidence_ids=["card_1#c0"]) for d in DIMENSIONS],
        profile=StudentProfile(goal=goal), gates=gates, **kw)


# description 5.4: Portfolio, all gates pass
EXAMPLE = {D.DEMAND_PAIN: 3.5, D.COMPETITION: 2.0, D.DIFFERENTIATION: 3.0,
           D.FEASIBILITY: 4.0, D.RISK: 3.5, D.LEARNING: 4.5}


def test_worked_example_step1_go_70_5():
    r = evaluate(make(EXAMPLE), CFG)
    assert r.score == 70.5
    assert r.verdict == Verdict.GO
    assert r.weakest_dimension == D.COMPETITION


def test_worked_example_step2_feasibility_weight_flip_is_borderline():
    w = {D(k): v for k, v in DEFAULT_WEIGHTS["portfolio"].items()}
    shifted = shift_weight(w, D.FEASIBILITY, 0.8)
    assert shifted[D.FEASIBILITY] == pytest.approx(20)
    assert sum(shifted.values()) == pytest.approx(100)
    assert weighted_score(EXAMPLE, shifted) == pytest.approx(69.87, abs=0.01)   # "about 69.9"
    r = evaluate(make(EXAMPLE), CFG)
    assert r.stability == "BORDERLINE"
    flips = {f["change"]: f for f in r.sensitivity["flips"]}
    assert flips["feasibility weight -20%"]["verdict"] == "PIVOT"
    assert r.sensitivity["runs"] == 14      # 6 weights x 2 + least-confident score x 2


def test_worked_example_step3_competition_to_3_gives_73_5():
    r = what_if(WhatIfRequest(**make(EXAMPLE).model_dump(), changes={D.COMPETITION: 3.0}), CFG)
    assert r.score == 73.5
    assert r.verdict == Verdict.GO
    w = {D(k): v for k, v in DEFAULT_WEIGHTS["portfolio"].items()}
    scores = {**EXAMPLE, D.COMPETITION: 3.0}
    assert weighted_score(scores, shift_weight(w, D.FEASIBILITY, 0.8)) == pytest.approx(73.07, abs=0.01)


def test_borderline_go_offers_no_whatif_but_pivot_does():
    pivot = {**EXAMPLE, D.COMPETITION: 1.0, D.DEMAND_PAIN: 2.5}
    r = evaluate(make(pivot), CFG)
    assert r.verdict == Verdict.PIVOT
    assert r.what_would_make_go, "a PIVOT must say what would make it GO"
    best = r.what_would_make_go[0]
    assert best.new_verdict == Verdict.GO and best.new_score >= 70


# ---- gates ------------------------------------------------------------------------------

@pytest.mark.parametrize("sources,platforms", [(2, 2), (3, 1), (0, 0)])
def test_evidence_gate_fails_to_insufficient_evidence(sources, platforms):
    g = GOOD_GATES.model_copy(update={"n_sources": sources, "n_platforms": platforms})
    r = evaluate(make(EXAMPLE, gates=g), CFG)
    assert r.verdict == Verdict.INSUFFICIENT
    assert r.gates["evidence"] == "fail" and r.gates["feasibility"] == "skipped"
    assert r.missing and "sources" in r.missing[0]


def test_evidence_gate_passes_at_exact_minimum():
    g = GOOD_GATES.model_copy(update={"n_sources": 3, "n_platforms": 2})
    assert evaluate(make(EXAMPLE, gates=g), CFG).gates["evidence"] == "pass"


def test_feasibility_gate_states_the_hours_gap():
    g = GOOD_GATES.model_copy(update={"estimated_effort_hours": 300, "available_hours": 200})
    r = evaluate(make(EXAMPLE, gates=g), CFG)
    assert r.verdict == Verdict.NO_GO and r.gates["feasibility"] == "fail"
    assert "gap 100 h" in r.reason


def test_feasibility_gate_equal_hours_passes():
    g = GOOD_GATES.model_copy(update={"estimated_effort_hours": 200, "available_hours": 200})
    assert evaluate(make(EXAMPLE, gates=g), CFG).gates["feasibility"] == "pass"


def test_unknown_effort_is_insufficient_not_a_guess():
    g = GOOD_GATES.model_copy(update={"estimated_effort_hours": None})
    r = evaluate(make(EXAMPLE, gates=g), CFG)
    assert r.verdict == Verdict.INSUFFICIENT and r.missing


def test_risk_gate_names_the_blocker():
    g = GOOD_GATES.model_copy(update={"risk_blocker": "stores children's health data"})
    r = evaluate(make(EXAMPLE, gates=g), CFG)
    assert r.verdict == Verdict.NO_GO and "children's health data" in r.reason
    assert r.gates["risk"] == "fail"


def test_duplicate_gate_names_product_unless_differentiation_is_3():
    g = GOOD_GATES.model_copy(update={"duplicate_product": "Notion"})
    low = {**EXAMPLE, D.DIFFERENTIATION: 2.5}
    r = evaluate(make(low, gates=g), CFG)
    assert r.verdict == Verdict.NO_GO and "Notion" in r.reason
    exempt = evaluate(make({**EXAMPLE, D.DIFFERENTIATION: 3.0}, gates=g), CFG)
    assert exempt.gates["duplicate"] == "pass"


def test_gates_are_checked_in_order():
    g = GOOD_GATES.model_copy(update={"estimated_effort_hours": 999, "risk_blocker": "x"})
    assert evaluate(make(EXAMPLE, gates=g), CFG).gates["risk"] == "skipped"


# ---- thresholds, floor, confidence ------------------------------------------------------

def _all(v: float) -> dict[D, float]:
    return {d: v for d in DIMENSIONS}


def test_exactly_t_go_is_go_and_just_below_is_pivot():
    assert evaluate(make(_all(3.5)), CFG).score == 70.0
    assert evaluate(make(_all(3.5)), CFG).verdict == Verdict.GO
    assert evaluate(make(_all(3.49)), CFG).verdict == Verdict.PIVOT


def test_exactly_t_no_is_pivot_and_below_is_no_go():
    assert evaluate(make(_all(2.5)), CFG).verdict == Verdict.PIVOT     # 50.0
    assert evaluate(make(_all(2.49)), CFG).verdict == Verdict.NO_GO


def test_floor_breach_gives_pivot_and_names_the_weakest_dimension():
    s = {**_all(4.5), D.RISK: 1.0}
    r = evaluate(make(s, goal=Goal.STARTUP), CFG)
    assert r.verdict == Verdict.PIVOT and r.weakest_dimension == D.RISK
    assert "floor" in r.reason


def test_floor_does_not_apply_to_learning():
    s = {**_all(4.5), D.LEARNING: 0.0}
    assert evaluate(make(s, goal=Goal.STARTUP), CFG).verdict == Verdict.GO


def test_low_confidence_abstains():
    r = evaluate(make(_all(4.5), conf=0.2, gates=GOOD_GATES.model_copy(update={"n_sources": 3})), CFG)
    assert r.verdict == Verdict.INSUFFICIENT and r.confidence < 0.5


def test_confidence_formula():
    r = evaluate(make(_all(4.0), conf=0.8), CFG)       # 0.7*0.8 + 0.3*min(1, 5/5)
    assert r.confidence == pytest.approx(0.86)


def test_abstained_score_is_reported_as_missing():
    req = make(_all(4.0))
    req.scores[0] = req.scores[0].model_copy(update={"abstained": True, "evidence_ids": []})
    r = evaluate(req, CFG)
    assert r.verdict == Verdict.INSUFFICIENT
    assert "abstained" in r.missing[0]


# ---- goals, determinism, validation ----------------------------------------------------

def test_same_idea_different_goal_gives_different_verdicts():
    s = {D.DEMAND_PAIN: 4.5, D.COMPETITION: 4.0, D.DIFFERENTIATION: 4.0,
         D.FEASIBILITY: 2.0, D.RISK: 3.0, D.LEARNING: 2.0}
    startup = evaluate(make(s, goal=Goal.STARTUP), CFG).verdict
    course = evaluate(make(s, goal=Goal.COURSE_PROJECT), CFG).verdict
    assert startup != course


@pytest.mark.parametrize("goal", list(DEFAULT_WEIGHTS))
def test_presets_add_to_100(goal):
    assert sum(DEFAULT_WEIGHTS[goal].values()) == 100


def test_same_input_same_output():
    a, b = evaluate(make(EXAMPLE), CFG), evaluate(make(EXAMPLE), CFG)
    assert a.model_dump() == b.model_dump()


def test_missing_dimension_rejected():
    req = make(EXAMPLE)
    req.scores.pop()
    with pytest.raises(InvalidScores):
        evaluate(req, CFG)


def test_config_overrides_change_thresholds():
    r = evaluate(make(EXAMPLE, config_overrides={"thresholds": {"T_go": 80}}), CFG)
    assert r.verdict == Verdict.PIVOT and r.thresholds["T_go"] == 80


def test_bad_weights_rejected():
    bad = {k: dict(v) for k, v in DEFAULT_WEIGHTS.items()}
    bad["startup"]["risk"] = 99
    with pytest.raises(ValueError):
        VerdictConfig(weights=bad)


def test_profile_available_hours():
    assert StudentProfile(hours_per_week=10, weeks_available=12, team_size=2).available_hours == 240
