"""Hand-check drafted labels (Guide 6.1 step 2: check at least 60 by hand and fix them).

    python jobs/finetune/check_labels.py --examples jobs/finetune/out/examples.jsonl --who ali --n 80

Shows each unchecked example (idea, profile, evidence, the drafted label). Press
   Enter  accept the drafted label        a number 0-5  correct the score         s  skip        q  save and quit
You are the judge: read the evidence and the rubric anchors (rubrics/<dimension>.yaml), not just the draft.
Checked rows get "checked": true, "checked_by", and keep the original in "draft_label" when you changed it.
Spread your 60+ over all six dimensions: the report prints how many you have per dimension.
"""

from __future__ import annotations

import argparse
import random

from ftcommon import DIMENSIONS, read_jsonl, rubrics, write_jsonl


def apply_check(ex: dict, who: str, score: float | None = None, confidence: float | None = None) -> dict:
    """Mark an example as hand-checked, optionally correcting score / confidence. Pure; tested."""
    out = dict(ex)
    new = dict(ex["label"])
    if score is not None:
        new["score"] = float(score)
    if confidence is not None:
        new["confidence"] = float(confidence)
    if new != ex["label"]:
        out["draft_label"], out["label"] = ex["label"], new
    out.update(checked=True, checked_by=who)
    return out


def pick(examples: list[dict], n: int, seed: int = 3) -> list[dict]:
    """Unchecked examples, round-robin over dimensions so the checked set covers all six."""
    rng = random.Random(seed)
    by_dim = {d: [e for e in examples if e["dimension"] == d and not e.get("checked")] for d in DIMENSIONS}
    for rows in by_dim.values():
        rng.shuffle(rows)
    out: list[dict] = []
    while len(out) < n and any(by_dim.values()):
        for d in DIMENSIONS:
            if by_dim[d] and len(out) < n:
                out.append(by_dim[d].pop())
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--examples", required=True)
    ap.add_argument("--who", required=True)
    ap.add_argument("--n", type=int, default=70)
    a = ap.parse_args(argv)
    examples = read_jsonl(a.examples)
    rub = rubrics()
    index = {e["example_id"]: i for i, e in enumerate(examples)}
    for ex in pick(examples, a.n):
        r = next(v for k, v in rub.items() if str(k) == ex["dimension"])
        print("\n" + "=" * 78)
        print(f"{ex['example_id']}  {ex['dimension']}  ({r.id})\nIDEA: {ex['idea']['title']}. {ex['idea']['description'][:300]}")
        p = ex.get("profile") or {}
        print(f"PROFILE: {p.get('hours_per_week')} h/wk x {p.get('weeks_available')} wk, team {p.get('team_size')}, goal {p.get('goal')}")
        print("FEATURES:", ex.get("features"))
        for e in ex["evidence"]:
            print(f"  [{e['evidence_id']}] {e['quote'][:200]}")
        print("ANCHORS:\n" + r.anchor_text())
        print(f"DRAFT: score {ex['label']['score']}  confidence {ex['label']['confidence']}  reason: {ex['label']['reason'][:200]}")
        ans = input("Enter=accept | 0-5=correct score | s=skip | q=quit > ").strip().lower()
        if ans == "q":
            break
        if ans == "s":
            continue
        score = float(ans) if ans.replace(".", "", 1).isdigit() and 0 <= float(ans) <= 5 else None
        examples[index[ex["example_id"]]] = apply_check(ex, a.who, score)
        write_jsonl(a.examples, examples)           # saved after every row: quit any time
    checked = [e for e in examples if e.get("checked")]
    print(f"\nchecked so far: {len(checked)} (need >= 60); per dimension: "
          + ", ".join(f"{d} {sum(1 for e in checked if e['dimension'] == d)}" for d in DIMENSIONS))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
