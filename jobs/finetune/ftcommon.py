"""Shared helpers for the fine-tuning jobs: repo paths, JSONL I/O and the rubric/prompt imports.

The prompt format comes from services/scorer/scorer/prompt.py so training data and inference
use the SAME text (Guide 6.1). Nothing here needs torch, a GPU or the network.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
for _p in ("libs/common", "services/scorer", "services/agents", "services/kb"):
    if str(ROOT / _p) not in sys.path:
        sys.path.insert(0, str(ROOT / _p))

DIMENSIONS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]
LEVELS = [0, 1, 2, 3, 4, 5]


def read_jsonl(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def write_jsonl(path: str | Path, rows: list[dict]) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows))
    tmp.replace(p)                       # atomic: a crash never leaves half a dataset


def level(score: float) -> int:
    """Score bucket 0..5 used for the coverage report."""
    return max(0, min(5, int(round(float(score)))))


def rubrics(directory: str | Path | None = None):
    from scorer.rubrics import load_rubrics
    return load_rubrics(str(directory or ROOT / "rubrics"))
