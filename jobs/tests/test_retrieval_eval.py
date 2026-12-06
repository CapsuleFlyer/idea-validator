"""Retrieval harness tests. The cards here are SYNTHETIC test data, written inline."""

from __future__ import annotations

import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "eval/retrieval"), str(ROOT / "scripts")]
import run_retrieval_eval as rr  # noqa: E402
from card_report import analyse  # noqa: E402


def test_metrics():
    assert rr.recall_at_k(["a", "b", "c"], {"b", "z"}, 3) == 0.5
    assert rr.reciprocal_rank(["x", "b"], {"b"}) == 0.5 and rr.reciprocal_rank(["x"], {"b"}) == 0.0
    assert rr.ndcg_at_k(["a", "b"], {"a", "b"}, 5) == pytest.approx(1.0)
    assert rr.ndcg_at_k(["x", "a"], {"a"}, 5) < 1.0


def test_evaluate_reports_misses():
    qs = [{"id": "q1", "query": "x", "relevant": ["a"]}, {"id": "q2", "query": "y", "relevant": ["z"]}]
    r = rr.evaluate(lambda q, n: ["a", "b"] if q == "x" else ["b"], qs)
    assert r["recall_at_5"] == 0.5 and r["misses"][0]["id"] == "q2"


def card(i: int, name: str, text: str, source: str = "hackernews") -> dict:
    return {"id": f"c{i}", "name": name, "summary": text, "problem": text, "customer": "", "niche_tags": ["education"],
            "stage": "unknown", "source": source, "url": f"https://example.com/{i}", "published_at": "2026-01-01", "text": text}


def test_keyword_search_end_to_end_and_gate(tmp_path):
    cards = [card(1, "FlashSlides", "turn lecture slides into flashcards"), card(2, "PotteryLog", "track kiln glaze tests"),
             card(3, "TideBook", "fishing tide tables planner")]
    (tmp_path / "cards.jsonl").write_text("".join(json.dumps(c) + "\n" for c in cards))
    (tmp_path / "q.jsonl").write_text("".join(json.dumps(q) + "\n" for q in [
        {"id": "q1", "query": "flashcards from lecture slides", "relevant": ["c1"]},
        {"id": "q2", "query": "kiln glaze", "relevant": ["c2"]}]))
    args = ["--queries", str(tmp_path / "q.jsonl"), "--cards", str(tmp_path / "cards.jsonl"), "--allow-fewer"]
    assert rr.main(args + ["--write-baseline", str(tmp_path / "base.json")]) == 0
    assert json.loads((tmp_path / "base.json").read_text())["recall_at_5"] == 1.0
    assert rr.main(args + ["--gate", str(tmp_path / "base.json")]) == 0
    (tmp_path / "base.json").write_text(json.dumps({"recall_at_5": 1.5}))      # impossible baseline -> gate fails
    assert rr.main(args + ["--gate", str(tmp_path / "base.json")]) == 1


def test_needs_twenty_hand_written_queries_and_rejects_template_rows(tmp_path):
    (tmp_path / "c.jsonl").write_text(json.dumps(card(1, "A", "alpha")) + "\n")
    (tmp_path / "q.jsonl").write_text(json.dumps({"id": "q1", "query": "alpha", "relevant": ["c1"]}) + "\n")
    assert rr.main(["--queries", str(tmp_path / "q.jsonl"), "--cards", str(tmp_path / "c.jsonl")]) == 1
    assert rr.main(["--queries", str(ROOT / "eval/retrieval/queries.template.jsonl"), "--cards", str(tmp_path / "c.jsonl"), "--allow-fewer"]) == 1


def test_card_report_requirement_check_ignores_synthetic_cards():
    seed = [card(i, f"S{i}", "x") | {"url": f"https://s{i}.invalid/x"} for i in range(30)]
    real = [card(100 + i, f"N{i}", "text", source=("github" if i % 2 else "devto")) for i in range(200)]
    r = analyse(seed + real)
    assert r["real_cards"] == 200 and r["synthetic_cards"] == 30 and not r["ok"]
    assert any("need 1500" in p for p in r["problems"]) and any("need 3" in p for p in r["problems"])
    big = [card(1000 + i, f"N{i}", "t", source=("github", "devto", "hackernews")[i % 3]) for i in range(1500)]
    assert analyse(big)["ok"]
