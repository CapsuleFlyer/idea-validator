from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path[:0] = [str(Path(__file__).parents[2] / "eval")]
from label_tool import cohens_kappa, merge, read  # noqa: E402

ROOT = Path(__file__).parents[2]


def rows(*labels):
    return [{"id": f"C{i}", "title": f"t{i}", "human": h} for i, h in enumerate(labels)]


def test_kappa_perfect_chance_and_partial():
    assert cohens_kappa(["GO", "NO-GO"], ["GO", "NO-GO"]) == 1.0
    assert cohens_kappa(["GO", "GO", "NO-GO", "NO-GO"], ["GO", "NO-GO", "GO", "NO-GO"]) == 0.0
    assert 0 < cohens_kappa(["GO", "GO", "NO-GO", "PIVOT"], ["GO", "GO", "NO-GO", "GO"]) < 1


def test_merge_needs_resolutions_before_writing_the_final_set():
    a, b = rows("GO", "PIVOT", "NO-GO"), rows("GO", "NO-GO", "NO-GO")
    m = merge(a, b, "ali", "sara")
    assert m["unresolved"] == 1 and m["final"] == [] and m["disagreements"][0]["id"] == "C1"
    m = merge(a, b, "ali", "sara", {"C1": "PIVOT"})
    assert [r["human"] for r in m["final"]] == ["GO", "PIVOT", "NO-GO"]
    assert "resolved" in m["final"][1]["labelled_by"] and "agreed" in m["final"][0]["labelled_by"]


def test_merge_rejects_blank_or_unknown_labels():
    with pytest.raises(ValueError):
        merge(rows("GO", ""), rows("GO", "GO"), "a", "b")
    with pytest.raises(ValueError):
        merge(rows("GO"), rows("GO"), "a", "b", {"C0": "MAYBE"})


def test_candidates_cover_every_kind_of_case_and_have_no_labels_yet():
    c = read(ROOT / "eval/candidates.jsonl")
    assert len(c) >= 30 and len({r["id"] for r in c}) == len(c)
    assert {r["design_intent"] for r in c} >= {"likely_go", "likely_no_go_hours", "likely_no_go_risk",
                                              "likely_no_go_duplicate", "borderline", "thin_evidence"}
    assert all(r["human"] == "" for r in c)
    assert all({"title", "description", "profile"} <= set(r) for r in c)
