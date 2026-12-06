"""Fine-tuning data pipeline tests (offline). Cards used here are SYNTHETIC, written inline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "jobs/finetune"), str(ROOT / "libs/common"), str(ROOT / "services/scorer")]

import build_dataset  # noqa: E402
import check_labels  # noqa: E402
import draft_labels  # noqa: E402
from ftcommon import read_jsonl, write_jsonl  # noqa: E402


def synthetic_cards(n: int = 40) -> list[dict]:
    topics = ["flashcards lecture slides study", "kiln glaze pottery tests", "ci pipeline slow builds developers",
              "expense splitting flat students", "habit tracker friends accountability", "alt text accessibility web pages"]
    return [{"id": f"s{i}", "name": f"Card{i}", "summary": f"{topics[i % 6]} idea number {i}", "problem": f"people struggle with {topics[i % 6]}",
             "customer": "", "niche_tags": ["education"], "stage": "unknown", "source": ("github", "devto", "hackernews")[i % 3],
             "url": f"https://example.org/{i}", "published_at": "2026-01-01", "text": f"{topics[i % 6]} detail {i} " * 6} for i in range(n)]


def test_offline_pipeline_end_to_end(tmp_path):
    cards = tmp_path / "cards.jsonl"
    write_jsonl(cards, synthetic_cards())
    ex_path = tmp_path / "examples.jsonl"
    assert draft_labels.main(["--cards", str(cards), "--offline", "--per-dimension", "50", "--out", str(ex_path)]) == 0
    examples = read_jsonl(ex_path)
    assert len(examples) >= 300 and all(e["checked"] is False and e["label_source"] == "offline-heuristic" for e in examples)
    assert {e["dimension"] for e in examples} == set(draft_labels.DIMENSIONS)
    ids = {e["evidence_id"] for ex in examples for e in ex["evidence"]}
    assert all(i in ids for ex in examples for i in ex["label"]["evidence_ids"])          # labels cite real chunk ids

    # hand-check 70 spread over the dimensions (simulated; a human does this with check_labels.py)
    for ex in check_labels.pick(examples, 70):
        examples[next(i for i, e in enumerate(examples) if e["example_id"] == ex["example_id"])] = check_labels.apply_check(ex, "tester")
    write_jsonl(ex_path, examples)
    out = tmp_path / "out"
    assert build_dataset.main(["--examples", str(ex_path), "--exclude-ids", str(tmp_path / "none.jsonl"), "--out", str(out)]) == 0
    train, val, test = (read_jsonl(out / f"{n}.jsonl") for n in ("train", "val", "test"))
    assert train and val and test and all(len(r["messages"]) == 3 for r in train + val + test)
    raw = read_jsonl(out / "test_examples.jsonl")
    assert all(e["checked"] for e in raw)
    train_ideas = {json.loads(r["messages"][2]["content"]).get("reason") for r in train}   # sanity: rows differ
    assert len(train_ideas) > 1


def test_split_never_shares_an_idea_across_train_val_test(tmp_path):
    write_jsonl(tmp_path / "c.jsonl", synthetic_cards())
    draft_labels.main(["--cards", str(tmp_path / "c.jsonl"), "--offline", "--per-dimension", "50", "--out", str(tmp_path / "e.jsonl")])
    ex = read_jsonl(tmp_path / "e.jsonl")
    for e in ex:
        e["checked"] = True
    train_all, test = build_dataset.split_by_idea(ex)
    train, val = build_dataset.split_by_idea(train_all, 0.1, 8)
    sets = [{e["idea_id"] for e in part} for part in (train, val, test)]
    assert sets[0].isdisjoint(sets[1]) and sets[0].isdisjoint(sets[2]) and sets[1].isdisjoint(sets[2])


def test_labelled_set_ideas_are_excluded_from_training(tmp_path):
    write_jsonl(tmp_path / "c.jsonl", synthetic_cards())
    draft_labels.main(["--cards", str(tmp_path / "c.jsonl"), "--offline", "--per-dimension", "50", "--out", str(tmp_path / "e.jsonl")])
    first = read_jsonl(tmp_path / "e.jsonl")[0]
    write_jsonl(tmp_path / "labelled.jsonl", [{"id": "L1", "title": first["idea"]["title"], "description": "x", "human": "GO"}])
    build_dataset.main(["--examples", str(tmp_path / "e.jsonl"), "--exclude-ids", str(tmp_path / "labelled.jsonl"), "--out", str(tmp_path / "o")])
    used = [json.loads(line) for name in ("train", "val", "test") for line in (tmp_path / "o" / f"{name}.jsonl").read_text().splitlines()]
    assert not any(first["idea"]["title"] in r["messages"][1]["content"].split("\n")[0] for r in used)


def test_apply_check_keeps_the_original_when_corrected():
    ex = {"example_id": "e", "label": {"score": 2.0, "confidence": 0.5, "evidence_ids": ["a"], "reason": "r"}}
    kept = check_labels.apply_check(ex, "ali")
    assert kept["checked"] and "draft_label" not in kept
    fixed = check_labels.apply_check(ex, "ali", score=4)
    assert fixed["label"]["score"] == 4.0 and fixed["draft_label"]["score"] == 2.0 and fixed["checked_by"] == "ali"


def test_every_rubric_has_a_worked_example_at_every_level():
    """Guide section 10: anchor for every score 0-5 AND at least one worked example per level."""
    from ftcommon import rubrics
    for dim, r in rubrics().items():
        assert sorted({e["level"] for e in r.examples}) == [0, 1, 2, 3, 4, 5], dim
        assert all(e["expected"]["score"] == e["level"] and e["input"] and e["reason"] for e in r.examples), dim
