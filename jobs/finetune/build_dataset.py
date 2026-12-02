"""Build the fine-tuning dataset (Guide 6.1): chat-format JSONL, split BY IDEA (never by row),
hand-checked rows kept for evaluation, labelled-set ideas excluded.

Input  (--examples): JSONL of {"idea_id","dimension","idea":{title,description},"evidence":[...],"label":{score,confidence,evidence_ids,reason},"checked":bool}
Output: train.jsonl, test.jsonl (test = the hand-checked examples of held-out ideas)

TODO(team): write the script that DRAFTS the labels with a hosted model from the knowledge base (>= 300 examples,
all six dimensions, all score levels) and check >= 60 by hand. This file only does the formatting and the split.
"""

from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "services" / "scorer"))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "libs" / "common"))


def to_chat(ex: dict, rubric_id: str) -> dict:
    ev = " ".join(f"[{e['evidence_id']}] {e['quote']}" for e in ex["evidence"])
    return {"messages": [
        {"role": "system", "content": f"Score the idea on {ex['dimension']} using rubric {rubric_id}. Reply with JSON only."},
        {"role": "user", "content": f"IDEA: {ex['idea']['title']}. {ex['idea']['description']}\nEVIDENCE: {ev}"},
        {"role": "assistant", "content": json.dumps(ex["label"])}]}


def split_by_idea(examples: list[dict], test_fraction: float = 0.2, seed: int = 7) -> tuple[list[dict], list[dict]]:
    ids = sorted({e["idea_id"] for e in examples})
    random.Random(seed).shuffle(ids)
    test_ids = set(ids[: max(1, int(len(ids) * test_fraction))])
    return [e for e in examples if e["idea_id"] not in test_ids], [e for e in examples if e["idea_id"] in test_ids]


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--examples", required=True)
    ap.add_argument("--exclude-ids", default="eval/labelled_ideas.jsonl", help="labelled-set ideas never used for training")
    ap.add_argument("--out", default="jobs/finetune/out")
    a = ap.parse_args(argv)
    banned = {json.loads(l)["id"] for l in Path(a.exclude_ids).read_text().splitlines() if l.strip()} if Path(a.exclude_ids).exists() else set()
    ex = [json.loads(l) for l in Path(a.examples).read_text().splitlines() if l.strip()]
    ex = [e for e in ex if e["idea_id"] not in banned]
    train, test = split_by_idea(ex)
    test = [e for e in test if e.get("checked")]
    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    for name, rows in (("train", train), ("test", test)):
        with (out / f"{name}.jsonl").open("w") as fh:
            for e in rows:
                fh.write(json.dumps(to_chat(e, f"{e['dimension']}@v1")) + "\n")
    print(f"train {len(train)}  test(hand-checked) {len(test)}  ideas excluded {len(banned)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
