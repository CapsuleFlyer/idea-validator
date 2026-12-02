from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "jobs/evaluation"), str(ROOT / "jobs/finetune")]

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


def test_chat_format_matches_the_guide():
    row = to_chat({"dimension": "demand_pain", "idea": {"title": "T", "description": "D"},
                   "evidence": [{"evidence_id": "c1#c0", "quote": "q"}], "label": {"score": 3}}, "demand_pain@v1")
    assert [m["role"] for m in row["messages"]] == ["system", "user", "assistant"]
    assert "[c1#c0] q" in row["messages"][1]["content"] and json.loads(row["messages"][2]["content"]) == {"score": 3}
