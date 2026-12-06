"""Load a card snapshot into a running KB (e.g. the one in the cluster) through its /ingest endpoint.

    kubectl -n idea-validator port-forward svc/kb 8001:8000      # in another terminal
    python scripts/load_snapshot.py services/kb/data/cards_snapshot.jsonl --kb http://localhost:8001

Safe to run twice: the KB drops duplicates. Prints how many cards were added and dropped per source.
"""

from __future__ import annotations

import argparse
import json
import sys
import urllib.request
from collections import defaultdict
from pathlib import Path


def batches(items: list, n: int):
    for i in range(0, len(items), n):
        yield items[i:i + n]


def post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(url, json.dumps(payload).encode(), {"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=120) as r:
        return json.load(r)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot")
    ap.add_argument("--kb", default="http://localhost:8001")
    ap.add_argument("--batch", type=int, default=100)
    a = ap.parse_args(argv)
    path = Path(a.snapshot)
    if not path.is_file():
        print(f"{path} not found", file=sys.stderr)
        return 1
    by_source: dict[str, list[dict]] = defaultdict(list)
    for line in path.read_text().splitlines():
        if line.strip():
            c = json.loads(line)
            by_source[c["source"]].append(c)
    total_added = total_dropped = 0
    for source, cards in by_source.items():
        added = dropped = 0
        for chunk in batches(cards, a.batch):
            res = post(f"{a.kb.rstrip('/')}/ingest", {"cards": chunk, "source": source})
            added += res.get("added", 0)
            dropped += res.get("dropped", 0)
        print(f"{source:12s} sent {len(cards):5d}  added {added:5d}  dropped {dropped:5d}")
        total_added, total_dropped = total_added + added, total_dropped + dropped
    print(f"total added {total_added}, dropped {total_dropped}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
