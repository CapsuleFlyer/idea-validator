"""Tune the verdict rules against the labelled set (Guide section 10). Offline and deterministic.

Workflow
  1. Run the system once on every labelled idea and keep what the scorers produced:
       python jobs/evaluation/run_eval.py --orchestrator http://localhost:8002 \
           --capture eval/results/captured_inputs.jsonl --out eval/results/before.json
  2. Replay those scores through the REAL engine (services/verdict) with different rules:
       python jobs/evaluation/tune_verdict.py --captured eval/results/captured_inputs.jsonl --cv 5
  3. If you accept the proposal, write it into the ConfigMap source and bump the version:
       ... --apply        (edits config/verdict.json; then copy it into k8s/base/configmap.yaml)

What is searched: T_go, T_no, floor, and (optionally, only for goals with enough labelled ideas)
the weights, moved in steps of 5 points within +/-10 of the preset. The candidates are ranked by
  (1) fewest FALSE GOs (system GO, human NO-GO: the dangerous error),
  (2) most agreement with the human verdicts,
  (3) smallest distance from the current rules (so we do not chase noise).
The INSUFFICIENT_EVIDENCE decisions come from gates and confidence, not from these numbers.
Use --cv to see how the tuning procedure does on ideas it did not see: if the cross-validated
agreement is far below the in-sample agreement, the rules are fitted too tightly (Guide 10.4).
"""

from __future__ import annotations

import argparse
import json
import sys
from copy import deepcopy
from itertools import permutations
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path[:0] = [str(ROOT / "services" / "verdict"), str(ROOT / "libs" / "common"), str(Path(__file__).resolve().parent)]

from evalmetrics import format_confusion, summarise  # noqa: E402
from idv_common.schemas import VerdictRequest  # noqa: E402
from verdict.config import VerdictConfig, load_config  # noqa: E402
from verdict.engine import evaluate  # noqa: E402

T_GO_GRID = [60.0, 62.5, 65.0, 67.5, 70.0, 72.5, 75.0, 77.5, 80.0]
T_NO_GRID = [35.0, 40.0, 45.0, 50.0, 55.0, 60.0]
FLOOR_GRID = [1.0, 1.5, 2.0]
WEIGHT_STEP = 5
WEIGHT_RANGE = 10


def load_captured(path: str | Path) -> list[dict]:
    rows = [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]
    for r in rows:
        if not {"id", "human", "inputs"} <= set(r):
            raise ValueError("each captured row needs id, human and inputs (run_eval.py --capture writes them)")
    return rows


def predict(inputs: dict, cfg: VerdictConfig) -> str:
    req = VerdictRequest.model_validate({"scores": inputs["scores"], "profile": inputs["profile"], "gates": inputs["gates"]})
    return evaluate(req, cfg).verdict.value


def score_config(rows: list[dict], cfg: VerdictConfig) -> dict:
    return summarise([(r["human"], predict(r["inputs"], cfg)) for r in rows])


def distance(cfg: VerdictConfig, base: VerdictConfig) -> float:
    d = (abs(cfg.thresholds.T_go - base.thresholds.T_go) / 10 + abs(cfg.thresholds.T_no - base.thresholds.T_no) / 10
         + abs(cfg.thresholds.floor - base.thresholds.floor))
    for goal, w in cfg.weights.items():
        d += sum(abs(w[k] - base.weights[goal][k]) for k in w) / 100
    return d


def _key(summary: dict, cfg: VerdictConfig, base: VerdictConfig) -> tuple:
    return (summary["false_go"], -summary["agreement"], distance(cfg, base))


def with_thresholds(cfg: VerdictConfig, t_go: float, t_no: float, floor: float) -> VerdictConfig | None:
    if t_no > t_go:
        return None
    out = cfg.model_copy(deep=True)
    out.thresholds.T_go, out.thresholds.T_no, out.thresholds.floor = t_go, t_no, floor
    return out


def tune_thresholds(rows: list[dict], base: VerdictConfig, start: VerdictConfig | None = None) -> VerdictConfig:
    start = start or base
    best, best_key = start, _key(score_config(rows, start), start, base)
    for t_go in T_GO_GRID:
        for t_no in T_NO_GRID:
            for floor in FLOOR_GRID:
                cand = with_thresholds(start, t_go, t_no, floor)
                if cand is None:
                    continue
                k = _key(score_config(rows, cand), cand, base)
                if k < best_key:
                    best, best_key = cand, k
    return best


def tune_weights(rows: list[dict], base: VerdictConfig, start: VerdictConfig, min_items: int = 5, passes: int = 3) -> VerdictConfig:
    """Coordinate search: move WEIGHT_STEP points from one dimension to another, keep it if the ranking key improves."""
    cfg = start.model_copy(deep=True)
    for goal in cfg.weights:
        n = sum(1 for r in rows if r["inputs"]["profile"]["goal"] == goal)
        if n < min_items:
            continue
        for _ in range(passes):
            improved = False
            for give, take in permutations(list(cfg.weights[goal]), 2):
                w = cfg.weights[goal]
                if w[give] - WEIGHT_STEP < 0 or abs(w[give] - WEIGHT_STEP - base.weights[goal][give]) > WEIGHT_RANGE \
                        or abs(w[take] + WEIGHT_STEP - base.weights[goal][take]) > WEIGHT_RANGE:
                    continue
                cand = cfg.model_copy(deep=True)
                cand.weights[goal][give] -= WEIGHT_STEP
                cand.weights[goal][take] += WEIGHT_STEP
                if _key(score_config(rows, cand), cand, base) < _key(score_config(rows, cfg), cfg, base):
                    cfg, improved = cand, True
            if not improved:
                break
    return cfg


def tune(rows: list[dict], base: VerdictConfig, weights: bool = False) -> VerdictConfig:
    cfg = tune_thresholds(rows, base)
    if weights:
        cfg = tune_weights(rows, base, cfg)
        cfg = tune_thresholds(rows, base, start=cfg)
    return cfg


def cross_validate(rows: list[dict], base: VerdictConfig, k: int = 5, weights: bool = False) -> dict:
    """k-fold over the ideas: tune on k-1 folds, score the held-out fold, pool the held-out predictions."""
    rows = sorted(rows, key=lambda r: r["id"])
    held, held_base = [], []
    for i in range(k):
        test = [r for j, r in enumerate(rows) if j % k == i]
        train = [r for j, r in enumerate(rows) if j % k != i]
        if not test or not train:
            continue
        cfg = tune(train, base, weights)
        held += [(r["human"], predict(r["inputs"], cfg)) for r in test]
        held_base += [(r["human"], predict(r["inputs"], base)) for r in test]
    return {"folds": k, "tuned_held_out": summarise(held), "untuned_held_out": summarise(held_base)}


def overrides(cfg: VerdictConfig, base: VerdictConfig) -> dict:
    out: dict = {}
    if cfg.thresholds != base.thresholds:
        out["thresholds"] = cfg.thresholds.model_dump()
    if cfg.weights != base.weights:
        out["weights"] = {g: w for g, w in cfg.weights.items() if w != base.weights[g]}
    return out


def bump(version: str) -> str:
    head = version.rstrip("0123456789")
    tail = version[len(head):]
    return f"{head}{int(tail) + 1}" if tail else f"{version}2"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--captured", default="eval/results/captured_inputs.jsonl")
    ap.add_argument("--config", default="config/verdict.json")
    ap.add_argument("--out", default="eval/results/tuning.json")
    ap.add_argument("--weights", action="store_true", help="also tune the per-goal weights (needs >= 5 ideas per goal)")
    ap.add_argument("--cv", type=int, default=0, help="k-fold cross-validation of the whole procedure (e.g. 5)")
    ap.add_argument("--apply", action="store_true", help="write the tuned rules into --config and bump versions.profile_weights")
    a = ap.parse_args(argv)

    rows = load_captured(a.captured)
    base = load_config(a.config)
    tuned = tune(rows, base, a.weights)
    before, after = score_config(rows, base), score_config(rows, tuned)
    report = {"n": len(rows), "before": before, "after": after, "overrides": overrides(tuned, base)}
    if a.cv:
        report["cross_validation"] = cross_validate(rows, base, a.cv, a.weights)

    print(format_confusion(before["confusion"], "BEFORE (current rules)"))
    print(f"agreement {before['agreement']}  false GO {before['false_go']}  missed GO {before['missed_go']}\n")
    print(format_confusion(after["confusion"], "AFTER (proposed rules)"))
    print(f"agreement {after['agreement']}  false GO {after['false_go']}  missed GO {after['missed_go']}")
    print("changes:", json.dumps(report["overrides"]) or "none")
    if a.cv:
        cv = report["cross_validation"]
        print(f"\n{a.cv}-fold, held-out ideas only: untuned agreement {cv['untuned_held_out']['agreement']} "
              f"(false GO {cv['untuned_held_out']['false_go']})  ->  tuned {cv['tuned_held_out']['agreement']} "
              f"(false GO {cv['tuned_held_out']['false_go']})")
        if cv["tuned_held_out"]["agreement"] + 0.05 < after["agreement"]:
            print("WARNING: held-out agreement is well below the in-sample figure: the rules are fitted too tightly.")
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(report, indent=2))

    if a.apply and report["overrides"]:
        raw = json.loads(Path(a.config).read_text())
        data = deepcopy(raw)
        data["thresholds"] = tuned.thresholds.model_dump()
        data["weights"] = tuned.weights
        data["versions"]["profile_weights"] = bump(raw["versions"]["profile_weights"])
        Path(a.config).write_text(json.dumps(data, indent=2) + "\n")
        print(f"\nwrote {a.config} (profile_weights -> {data['versions']['profile_weights']}). "
              "Copy it into k8s/base/configmap.yaml and write an ADR that justifies each change.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
