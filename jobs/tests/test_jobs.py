from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "jobs/evaluation"), str(ROOT / "jobs/finetune"), str(ROOT / "libs/common"), str(ROOT / "services/scorer")]

from build_dataset import split_by_idea, to_chat
from run_eval import confusion, summarise


def test_confusion_and_false_go_reported_separately():
    pairs = [("GO", "GO"), ("NO-GO", "GO"), ("GO", "PIVOT"), ("NO-GO", "NO-GO")]
    s = summarise(pairs)
    assert s["agreement"] == 0.5 and s["false_go"] == 1 and s["missed_go"] == 1
    assert confusion(pairs)["NO-GO"]["GO"] == 1


def test_split_is_by_idea_never_by_row():
    ex = [{"idea_id": f"i{i % 10}", "dimension": "risk", "n": i} for i in range(100)]
    train, test = split_by_idea(ex)
    assert {e["idea_id"] for e in train}.isdisjoint({e["idea_id"] for e in test}) and train and test


def _example():
    return {"idea_id": "i1", "dimension": "demand_pain", "rubric_version": "demand_pain@v1",
            "idea": {"title": "Test idea", "description": "A description long enough"},
            "profile": {"hours_per_week": 10, "weeks_available": 12, "team_size": 2, "goal": "portfolio", "skills": ["python"]},
            "features": {"n_sources": 2.0},
            "evidence": [{"evidence_id": "c1#c0", "card_id": "c1", "quote": "q", "source": "github", "url": "https://x.example/1"}],
            "label": {"score": 3, "confidence": 0.7, "evidence_ids": ["c1#c0"], "reason": "r"}}


def test_chat_format_matches_the_guide_and_the_scorer_prompt():
    """Training rows must be byte-identical to what the scorer sends at inference (without anchors)."""
    from build_dataset import _rubric
    from idv_common.schemas import EvidenceItem, IdeaIn, ScoreRequest, StudentProfile
    from scorer.prompt import build_messages
    ex = _example()
    row = to_chat(ex)
    assert [m["role"] for m in row["messages"]] == ["system", "user", "assistant"]
    assert "[c1#c0] q" in row["messages"][1]["content"] and json.loads(row["messages"][2]["content"])["score"] == 3
    req = ScoreRequest(dimension="demand_pain", idea=IdeaIn(title="Test idea", description="A description long enough"),
                       evidence=[EvidenceItem.model_validate(ex["evidence"][0])],
                       profile=StudentProfile.model_validate(ex["profile"]), features=ex["features"])
    assert row["messages"][:2] == build_messages(_rubric("demand_pain", "demand_pain@v1"), req, with_anchors=False)
