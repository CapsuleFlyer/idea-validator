"""Build the fine-tuning dataset (Guide 6.1) from the drafted examples (draft_labels.py, then check_labels.py).

    python jobs/finetune/build_dataset.py --examples jobs/finetune/out/examples.jsonl --out jobs/finetune/out

Writes  train.jsonl / val.jsonl   chat format, split BY IDEA (one idea is never in two splits)
        test.jsonl                chat format, ONLY hand-checked rows of held-out ideas
        test_examples.jsonl       the same test rows in raw form (idea, evidence, human label) for compare_models.py
and refuses nothing silently: it prints warnings when the spec minimums (>= 300 examples, >= 60 hand-checked) are not met.

The prompt text comes from services/scorer/scorer/prompt.py, the SAME functions the scorer uses at inference, so the
model sees in training exactly what it sees in production (the tuned model has the rubric baked in: no anchors).
Ideas in the labelled set (eval/labelled_ideas.jsonl) are excluded by id AND by title: never train on them (Guide 10.1).
"""

from __future__ import annotations

import argparse
import json
import random
import re
import sys
from pathlib import Path

from ftcommon import ROOT, read_jsonl, write_jsonl

MIN_EXAMPLES, MIN_CHECKED = 300, 60


def _rubric(dimension: str, rubric_id: str):
    from idv_common.schemas import Dimension
    from scorer.rubrics import Rubric
    m = re.fullmatch(r"(\w+)@v(\d+)", rubric_id)
    version = int(m.group(2)) if m else 1
    return Rubric(Dimension(dimension), version, {}, [], [])


def to_chat(ex: dict, rubric_id: str | None = None) -> dict:
    """One training row in the Guide's chat format, produced by the scorer's own prompt code."""
    from idv_common.schemas import EvidenceItem, IdeaIn, ScoreRequest, StudentProfile
    from scorer.prompt import build_messages
    req = ScoreRequest(
        dimension=ex["dimension"], idea=IdeaIn.model_validate(ex["idea"]),
        evidence=[EvidenceItem.model_validate(e) for e in ex["evidence"]],
        profile=StudentProfile.model_validate(ex["profile"]) if ex.get("profile") else None,
        features=ex.get("features") or {})
    msgs = build_messages(_rubric(ex["dimension"], rubric_id or ex.get("rubric_version", f"{ex['dimension']}@v1")), req, with_anchors=False)
    return {"messages": msgs + [{"role": "assistant", "content": json.dumps(ex["label"], ensure_ascii=False)}]}


def split_by_idea(examples: list[dict], test_fraction: float = 0.2, seed: int = 7) -> tuple[list[dict], list[dict]]:
    ids = sorted({e["idea_id"] for e in examples})
    random.Random(seed).shuffle(ids)
    test_ids = set(ids[: max(1, int(len(ids) * test_fraction))])
    return [e for e in examples if e["idea_id"] not in test_ids], [e for e in examples if e["idea_id"] in test_ids]


def banned(path: str) -> tuple[set[str], set[str]]:
    p = Path(path)
    if not p.exists():
        return set(), set()
    rows = read_jsonl(p)
    return {r["id"] for r in rows}, {re.sub(r"\W+", "", r["title"].lower()) for r in rows}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--examples", required=True)
    ap.add_argument("--exclude-ids", default=str(ROOT / "eval/labelled_ideas.jsonl"), help="labelled-set ideas, never trained on")
    ap.add_argument("--out", default="jobs/finetune/out")
    ap.add_argument("--seed", type=int, default=7)
    a = ap.parse_args(argv)

    ids, titles = banned(a.exclude_ids)
    ex = read_jsonl(a.examples)
    keep = [e for e in ex if e["idea_id"] not in ids and re.sub(r"\W+", "", e["idea"]["title"].lower()) not in titles]
    dropped = len(ex) - len(keep)
    train_all, test = split_by_idea(keep, 0.2, a.seed)
    train, val = split_by_idea(train_all, 0.1, a.seed + 1)
    test = [e for e in test if e.get("checked")]
    out = Path(a.out)
    for name, rows in (("train", train), ("val", val), ("test", test)):
        write_jsonl(out / f"{name}.jsonl", [to_chat(e) for e in rows])
    write_jsonl(out / "test_examples.jsonl", test)
    print(f"train {len(train)}  val {len(val)}  test (hand-checked, held-out ideas) {len(test)}  "
          f"excluded as labelled-set ideas: {dropped}")
    sources = {e.get("label_source", "?") for e in keep}
    checked_total = sum(1 for e in keep if e.get("checked"))
    if len(keep) < MIN_EXAMPLES:
        print(f"WARNING: {len(keep)} examples; the spec needs >= {MIN_EXAMPLES}", file=sys.stderr)
    if checked_total < MIN_CHECKED:
        print(f"WARNING: {checked_total} hand-checked examples; the spec needs >= {MIN_CHECKED} (run check_labels.py)", file=sys.stderr)
    if len(test) < 20:
        print(f"WARNING: only {len(test)} hand-checked TEST rows: the comparison table will be too noisy to trust. "
              f"Check more rows or use a larger share of ideas for test.", file=sys.stderr)
    if "offline-heuristic" in sources:
        print("WARNING: some labels are offline-heuristic (pipeline test only); do not submit a model trained on them", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
