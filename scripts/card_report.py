"""Report on the card snapshot: how close are we to the requirement (>= 1,500 cards from >= 3 sources),
and is the data healthy (duplicates, empty text, old cards, thin niches)? Output goes into the report's
knowledge-base section.

    python scripts/card_report.py services/kb/data/cards_snapshot.jsonl [--md docs/data-report.md]
Exit code 1 when a requirement is not met.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit

TARGET_CARDS, TARGET_SOURCES = 1500, 3


def norm_url(url: str) -> str:
    p = urlsplit(url.strip().lower())
    return f"{p.netloc}{p.path.rstrip('/')}" + (f"?{p.query}" if "id=" in p.query else "")


def analyse(cards: list[dict], now: datetime | None = None) -> dict:
    now = now or datetime.now(UTC)
    real = [c for c in cards if ".invalid" not in c.get("url", "")]            # synthetic seed cards use .invalid
    by_source = Counter(c["source"] for c in real)
    by_niche: Counter[str] = Counter(t for c in real for t in c.get("niche_tags", []) or ["general"])
    urls = Counter(norm_url(c["url"]) for c in real)
    dated = [c["published_at"][:10] for c in real if c.get("published_at")]
    fetched = [c["fetched_at"] for c in real if c.get("fetched_at")]
    age_days = None
    if fetched:
        latest = datetime.fromisoformat(max(fetched).replace("Z", "+00:00"))
        age_days = round((now - latest).total_seconds() / 86400, 1)
    sources_ok = [s for s, n in by_source.items() if n >= 50]
    problems = []
    if len(real) < TARGET_CARDS:
        problems.append(f"{len(real)} real cards, need {TARGET_CARDS}")
    if len(sources_ok) < TARGET_SOURCES:
        problems.append(f"{len(sources_ok)} source(s) with >= 50 cards, need {TARGET_SOURCES}: {dict(by_source)}")
    return {
        "total_cards": len(cards), "real_cards": len(real), "synthetic_cards": len(cards) - len(real),
        "by_source": dict(by_source), "by_niche": dict(by_niche.most_common()),
        "duplicate_urls": sum(n - 1 for n in urls.values() if n > 1),
        "empty_text": sum(1 for c in real if not (c.get("text") or c.get("summary") or "").strip()),
        "published_range": [min(dated), max(dated)] if dated else None, "latest_fetch_age_days": age_days,
        "thin_niches": sorted(n for n, c in by_niche.items() if c < 5), "problems": problems, "ok": not problems,
    }


def to_markdown(r: dict) -> str:
    rows = "\n".join(f"| {s} | {n} |" for s, n in sorted(r["by_source"].items(), key=lambda x: -x[1]))
    niches = "\n".join(f"| {s} | {n} |" for s, n in list(r["by_niche"].items())[:15])
    return (f"# Knowledge-base data report\n\nReal cards: **{r['real_cards']}** (target {TARGET_CARDS}); synthetic seed cards still "
            f"present: {r['synthetic_cards']}. Duplicate URLs: {r['duplicate_urls']}. Empty text: {r['empty_text']}. "
            f"Published range: {r['published_range']}. Newest fetch: {r['latest_fetch_age_days']} days ago.\n\n"
            f"| Source | Cards |\n|---|---|\n{rows}\n\n| Niche (top 15) | Cards |\n|---|---|\n{niches}\n\n"
            f"Thin niches (< 5 cards): {', '.join(r['thin_niches']) or 'none'}\n\n"
            f"Requirement check: {'PASS' if r['ok'] else 'FAIL: ' + '; '.join(r['problems'])}\n")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("snapshot")
    ap.add_argument("--md", default="")
    a = ap.parse_args(argv)
    path = Path(a.snapshot)
    if not path.is_file():
        print(f"{path} does not exist yet: run the collection first (docker-compose.collect.yml)", file=sys.stderr)
        return 1
    cards = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    r = analyse(cards)
    print(json.dumps({k: v for k, v in r.items() if k != "by_niche"}, indent=2))
    if a.md:
        Path(a.md).write_text(to_markdown(r))
    return 0 if r["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
