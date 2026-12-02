"""Replay command: show (and, with the orchestrator in REPLAY mode, re-run) a stored run using
recorded tool results.

    python -m agentops.replay run_90 --api http://agentops:8000
"""

from __future__ import annotations

import argparse
import json
import sys

import httpx


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("run_id")
    ap.add_argument("--api", default="http://agentops:8000")
    args = ap.parse_args(argv)
    with httpx.Client(base_url=args.api, timeout=10) as c:
        tr = c.get(f"/runs/{args.run_id}/trace")
        if tr.status_code == 404:
            print(f"no trace for {args.run_id}", file=sys.stderr)
            return 1
        rec = c.get(f"/runs/{args.run_id}/recordings").json()["recordings"]
        summ = c.get(f"/runs/{args.run_id}/summary").json()
    for r in tr.json()["records"]:
        print(f"{r['step_id']:>3} {r['agent']:<22} {r['kind']:<9} {r['latency_ms']:>5} ms  "
              f"{r.get('tool') or ''} {('ERR ' + r['error']) if r['error'] else ''}")
    print(json.dumps({"summary": summ, "recordings": len(rec)}, indent=2, default=str))
    print(f"\nTo re-run with no network or model: ORCHESTRATOR_MODE=replay REPLAY_RUN_ID={args.run_id}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
