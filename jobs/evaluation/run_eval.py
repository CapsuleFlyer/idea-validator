"""Evaluation harness (M13): run the system on the labelled ideas, build the confusion
matrix against the human verdicts, report the dangerous error (false GO) separately, and fail
if it regresses against the stored baseline. Runs as a Kubernetes Job and nightly from Jenkins.

    python jobs/evaluation/run_eval.py --orchestrator http://orchestrator:8000 \
        --labels eval/labelled_ideas.jsonl --baseline eval/baseline.json --out eval/results/latest.json

Label format (one JSON per line): {"id","title","description","profile":{...},"human":"GO|PIVOT|NO-GO|INSUFFICIENT_EVIDENCE","labelled_by":"name"}
NEVER train the scoring model on these ideas (Guide section 10).
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections import Counter
from pathlib import Path

import httpx

CLASSES = ["GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE"]


def confusion(pairs: list[tuple[str, str]]) -> dict[str, dict[str, int]]:
    m = {h: {p: 0 for p in CLASSES} for h in CLASSES}
    for human, pred in pairs:
        m[human][pred] += 1
    return m


def summarise(pairs: list[tuple[str, str]]) -> dict:
    n = len(pairs) or 1
    return {
        "n": len(pairs), "agreement": round(sum(h == p for h, p in pairs) / n, 3),
        # calling GO on an idea the humans marked NO-GO is worse than missing a good idea (Guide 10.3)
        "false_go": sum(1 for h, p in pairs if p == "GO" and h == "NO-GO"),
        "missed_go": sum(1 for h, p in pairs if h == "GO" and p != "GO"),
        "confusion": confusion(pairs), "predicted": dict(Counter(p for _, p in pairs)),
    }


def run_one(client: httpx.Client, base: str, item: dict, timeout: float = 120) -> str:
    run_id = f"eval_{item['id']}_{int(time.time())}"
    body = {"run_id": run_id, "kind": "validate", "profile": item["profile"],
            "idea": {"title": item["title"], "description": item["description"], "niche": item.get("niche")}}
    client.post(f"{base}/runs", json=body).raise_for_status()
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(f"{base}/runs/{run_id}").json()
        if st["status"] == "done":
            return st["result"]["verdict"]["verdict"]
        if st["status"] == "failed":
            raise RuntimeError(f"{item['id']}: {st['error']}")
        time.sleep(0.5)
    raise TimeoutError(item["id"])


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--orchestrator", default="http://orchestrator:8000")
    ap.add_argument("--labels", default="eval/labelled_ideas.jsonl")
    ap.add_argument("--baseline", default="eval/baseline.json")
    ap.add_argument("--out", default="eval/results/latest.json")
    ap.add_argument("--min-agreement-drop", type=float, default=0.05)
    a = ap.parse_args(argv)
    items = [json.loads(line) for line in Path(a.labels).read_text().splitlines() if line.strip()]
    pairs = []
    with httpx.Client(timeout=30) as c:
        for it in items:
            pairs.append((it["human"], run_one(c, a.orchestrator, it)))
    result = summarise(pairs)
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(result, indent=2))
    print(json.dumps({k: v for k, v in result.items() if k != "confusion"}, indent=2))
    base = Path(a.baseline)
    if base.exists():
        old = json.loads(base.read_text())
        if result["agreement"] < old["agreement"] - a.min_agreement_drop or result["false_go"] > old["false_go"]:
            print(f"REGRESSION vs baseline: agreement {old['agreement']} -> {result['agreement']}, "
                  f"false_go {old['false_go']} -> {result['false_go']}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
