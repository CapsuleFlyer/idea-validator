#!/usr/bin/env bash
# Collect real cards (needs internet) and keep a committed snapshot, so the system never depends on a site being up.
#   scripts/collect_cards.sh run      start kb + toolgate, run every scout, export the snapshot
#   scripts/collect_cards.sh report   check the snapshot against the requirement (>= 1,500 cards, >= 3 sources)
# Needs CONTACT_EMAIL in .env (it goes into the User-Agent so site owners can reach you).
set -euo pipefail
cd "$(dirname "$0")/.."
DC="docker compose -f docker-compose.yml -f docker-compose.collect.yml"
SNAP=services/kb/data/cards_snapshot.jsonl
case "${1:-run}" in
  run)
    $DC up -d --build kb toolgate
    until curl -fs localhost:8001/health >/dev/null; do sleep 2; done
    $DC run --rm --build scouts --source all --limit 300
    $DC cp kb:/data/cards.jsonl "$SNAP"
    $DC cp kb:/data/ingestion_runs.jsonl docs/ingestion_runs.jsonl || true
    python3 scripts/card_report.py "$SNAP" --md docs/data-report.md || echo "Not there yet: run again later (scouts are rate limited) or add sources."
    ;;
  report) python3 scripts/card_report.py "$SNAP" --md docs/data-report.md ;;
  *) echo "usage: $0 run|report" >&2; exit 2 ;;
esac
