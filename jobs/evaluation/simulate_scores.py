"""SIMULATED scorer outputs, for demonstrating the tuning pipeline when the hosted model is unavailable.

THIS IS NOT A MEASUREMENT OF ANY MODEL. It takes scores the system really produced (captured with
run_eval.py --capture), adds seeded random noise, and writes a file whose every row says "simulated": true.
The verdict engine and the tuner then run on it exactly as on real scores, so the PIPELINE is shown working,
but the agreement / false-GO numbers it produces say nothing about how good a real model is.
Anything made from this file must be labelled SIMULATED in the report, screenshots and demo.

    python jobs/evaluation/simulate_scores.py --captured eval/results/stub_captured_inputs.jsonl \
        --out eval/results/SIMULATED_captured_inputs.jsonl --seed 7 --noise 0.6
    python jobs/evaluation/tune_verdict.py --captured eval/results/SIMULATED_captured_inputs.jsonl \
        --out eval/results/SIMULATED_tuning.json --cv 5        # never add --apply
"""

from __future__ import annotations

import argparse
import copy
import json
import random
from pathlib import Path


def simulate(rows: list[dict], seed: int = 7, noise: float = 0.6) -> list[dict]:
    rng = random.Random(seed)
    out = []
    for r in rows:
        new = copy.deepcopy(r)
        for s in new["inputs"]["scores"]:
            if s.get("abstained"):
                continue                                   # an abstention stays an abstention
            s["score"] = round(min(5.0, max(0.0, s["score"] + rng.gauss(0, noise))), 1)
            s["confidence"] = round(min(1.0, max(0.0, s["confidence"] + rng.gauss(0, 0.05))), 2)
            s["model"] = "SIMULATED"
        new["simulated"] = True
        out.append(new)
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--captured", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--noise", type=float, default=0.6, help="std-dev of the noise added to each score (0-5 scale)")
    a = ap.parse_args(argv)
    if "SIMULATED" not in Path(a.out).name:
        ap.error("the output file name must contain SIMULATED so it cannot be mistaken for a real result")
    rows = [json.loads(line) for line in Path(a.captured).read_text().splitlines() if line.strip()]
    sim = simulate(rows, a.seed, a.noise)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in sim))
    print(f"wrote {len(sim)} SIMULATED rows to {a.out} (seed {a.seed}, noise {a.noise}). Label everything made from it SIMULATED.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
