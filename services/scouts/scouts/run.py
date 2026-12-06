"""M4 Scout agents: bring new data in. They NEVER touch the internet themselves: every fetch
goes through the tool layer (toolgate, M5), and cards go to the knowledge base (kb /ingest).

Sources: hackernews (Firebase API), github (REST search), devto (Forem API): three official, keyless
APIs. reddit and producthunt need OAuth keys and are skipped (see sources.skip_reason).

Run on a schedule (k8s/base/cronjobs.yaml) or on demand:
    python -m scouts.run --source hn|github|devto|all --limit 100 --toolgate http://toolgate:8000 --kb http://kb:8000
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

import httpx
from idv_common.logjson import configure_logging
from idv_common.schemas import IdeaCard

from .niche import niche_of  # noqa: F401  (re-exported)
from .sources import SourceReport, devto_cards, github_cards, skip_reason

log = logging.getLogger("scouts")
Fetch = Callable[[str], Awaitable[dict[str, Any]]]
HN = "https://hacker-news.firebaseio.com/v0"
KEYWORDS = re.compile(r"\b(show hn|ask hn|launch|built|tool|app|startup|alternative|wish|looking for)\b", re.IGNORECASE)


def hn_item_to_card(item: dict[str, Any]) -> IdeaCard | None:
    title = (item.get("title") or "").strip()
    if not title or item.get("dead") or item.get("deleted") or item.get("type") not in ("story", None):
        return None
    text = re.sub(r"<[^>]+>", " ", item.get("text") or "")
    full = f"{title}. {text}".strip()
    if not KEYWORDS.search(full) and len(full) < 80:
        return None
    published = datetime.fromtimestamp(item.get("time", 0), UTC).strftime("%Y-%m-%d") if item.get("time") else None
    return IdeaCard(
        id=f"hn_{item['id']}", name=title[:120], summary=title[:200], problem=text.strip()[:500], customer="",
        niche_tags=niche_of(full), stage="launched" if title.lower().startswith("show hn") else "unknown",
        source="hackernews", url=f"https://news.ycombinator.com/item?id={item['id']}", published_at=published, text=full[:2000])


async def hn_cards(fetch: Fetch, limit: int = 50, kind: str = "showstories") -> list[IdeaCard]:
    ids = (await fetch(f"{HN}/{kind}.json")).get("json") or []
    cards: list[IdeaCard] = []
    for i in ids[:limit]:
        try:
            item = (await fetch(f"{HN}/item/{i}.json")).get("json")
        except Exception as exc:               # one bad item must not stop the run
            log.warning("item failed", extra={"item": i, "error": type(exc).__name__})
            continue
        card = hn_item_to_card(item or {})
        if card:
            cards.append(card)
    return cards


def toolgate_fetch(base: str, transport: httpx.AsyncBaseTransport | None = None) -> Fetch:
    async def fetch(url: str) -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=30, transport=transport) as c:
            r = await c.post(f"{base.rstrip('/')}/fetch", json={"url": url})
            r.raise_for_status()
            return r.json()
    return fetch


async def ingest(kb: str, cards: list[IdeaCard], source: str, transport: httpx.AsyncBaseTransport | None = None) -> dict:
    async with httpx.AsyncClient(timeout=60, transport=transport) as c:
        r = await c.post(f"{kb.rstrip('/')}/ingest", json={"cards": [x.model_dump() for x in cards], "source": source})
        r.raise_for_status()
        return r.json()


SOURCES = {"hn": "hackernews", "github": "github", "devto": "devto"}


async def run_source(name: str, fetch: Fetch, limit: int) -> tuple[list[IdeaCard], SourceReport]:
    if reason := skip_reason(name):
        return [], SourceReport(name, skipped_reason=reason)
    if name == "hn":
        cards: list[IdeaCard] = []
        for kind in ("showstories", "askstories", "beststories"):
            cards += await hn_cards(fetch, limit, kind)
        return cards, SourceReport("hn", cards=len(cards))
    if name == "github":
        return await github_cards(fetch, pages=max(1, limit // 100))
    if name == "devto":
        return await devto_cards(fetch, pages=max(1, limit // 100))
    return [], SourceReport(name, skipped_reason="unknown source")


async def main_async(args: argparse.Namespace) -> int:
    names = ["hn", "github", "devto"] if args.source == "all" else [args.source]
    status = 0
    for name in names:
        cards, rep = await run_source(name, toolgate_fetch(args.toolgate), args.limit)
        if rep.skipped_reason:
            log.warning("source skipped", extra={"source": name, "reason": rep.skipped_reason})
            status = status or (2 if args.source == name else 0)
            continue
        run = await ingest(args.kb, cards, SOURCES.get(name, name))
        log.info("ingestion run", extra={**{k: v for k, v in run.items() if k != "dropped_detail"},
                                         "failures": rep.failures, "aborted": rep.aborted})
    return status


def cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default="hn")
    ap.add_argument("--limit", type=int, default=50, help="hn: items per list; github/devto: ~cards per query (100 = 1 page)")
    ap.add_argument("--toolgate", default="http://toolgate:8000")
    ap.add_argument("--kb", default="http://kb:8000")
    configure_logging("INFO", "scouts")
    return asyncio.run(main_async(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(cli())
