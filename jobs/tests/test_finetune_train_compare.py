"""Tests for the parts of train_lora.py / compare_models.py that need no GPU and no model. The rows are inline SYNTHETIC data."""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).parents[2]
sys.path[:0] = [str(ROOT / "jobs/finetune"), str(ROOT / "libs/common"), str(ROOT / "services/scorer")]

from compare_models import score_rows, table, worst_regression  # noqa: E402
from train_lora import ALIASES, pick_kwargs  # noqa: E402


class NewTRL:                     # newer name: max_length, eval_strategy
    def __init__(self, output_dir, max_length=0, eval_strategy="no"): ...


class OldTRL:                     # older names: max_seq_length, evaluation_strategy
    def __init__(self, output_dir, max_seq_length=0, evaluation_strategy="no"): ...


def test_train_kwargs_adapt_to_the_installed_trl_version():
    wanted = {"output_dir": "o", "max_length": 1536, "eval_strategy": "epoch", "unknown_arg": 1}
    assert pick_kwargs(NewTRL, wanted, ALIASES) == {"output_dir": "o", "max_length": 1536, "eval_strategy": "epoch"}
    assert pick_kwargs(OldTRL, wanted, ALIASES) == {"output_dir": "o", "max_seq_length": 1536, "evaluation_strategy": "epoch"}


def row(i, human, pred, valid=True, cited=2, real=2, ms=100, dim="risk"):
    return {"example_id": f"e{i}", "dimension": dim, "human": human, "pred": pred, "valid": valid, "cited": cited, "real": real,
            "latency_ms": ms, "cost_usd": 0.001}


def test_score_rows_metrics():
    rows = [row(1, 3, 3), row(2, 3, 5), row(3, 2, None, valid=False, cited=0, real=0), row(4, 4, 4.5, cited=2, real=1)]
    m = score_rows(rows)
    assert m["n"] == 4 and m["valid_json_rate"] == 0.75
    assert m["mae"] == round((0 + 2 + 0.5) / 3, 3) and m["within_1"] == round(2 / 3, 3)
    assert m["real_evidence_id_share"] == round(5 / 6, 3)
    assert "| tuned |" in table({"tuned": m})


def test_worst_regression_picks_the_biggest_loss_and_counts_invalid_as_error_5():
    base = [row(1, 3, 3), row(2, 3, 3), row(3, 3, 4)]
    tuned = [row(1, 3, 3), row(2, 3, None, valid=False), row(3, 3, 3)]
    w = worst_regression(base, tuned)
    assert w["example_id"] == "e2" and w["extra_error"] == 5.0
    assert worst_regression(base, base) is None
