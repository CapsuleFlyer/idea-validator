from __future__ import annotations

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "evaluation"))
from simulate_scores import main, simulate  # noqa: E402


def rows():
    return [{"id": f"C{i}", "human": "GO", "inputs": {"profile": {}, "gates": {}, "scores": [
        {"dimension": "demand_pain", "score": 4.0, "confidence": 0.8, "abstained": False, "model": "stub"},
        {"dimension": "risk", "score": 0.0, "confidence": 0.0, "abstained": True, "model": "stub"}]}} for i in range(5)]


def test_rows_are_flagged_noisy_in_range_and_the_original_is_untouched():
    orig = rows()
    sim = simulate(orig, seed=1, noise=0.6)
    assert all(r["simulated"] is True for r in sim) and not any("simulated" in r for r in orig)
    assert orig[0]["inputs"]["scores"][0]["score"] == 4.0 and orig[0]["inputs"]["scores"][0]["model"] == "stub"
    for r in sim:
        d, risk = r["inputs"]["scores"]
        assert 0 <= d["score"] <= 5 and d["model"] == "SIMULATED" and r["human"] == "GO"
        assert risk["abstained"] is True and risk["model"] == "stub"          # abstentions are left alone
    assert len({r["inputs"]["scores"][0]["score"] for r in sim}) > 1            # noise really was added


def test_same_seed_same_output():
    assert simulate(rows(), seed=3) == simulate(rows(), seed=3)
    assert simulate(rows(), seed=3) != simulate(rows(), seed=4)


def test_output_name_must_say_simulated(tmp_path):
    src = tmp_path / "in.jsonl"
    src.write_text('{"id":"C1","human":"GO","inputs":{"profile":{},"gates":{},"scores":[]}}\n')
    with pytest.raises(SystemExit):
        main(["--captured", str(src), "--out", str(tmp_path / "result.jsonl")])
    assert main(["--captured", str(src), "--out", str(tmp_path / "SIMULATED_result.jsonl")]) == 0
