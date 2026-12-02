"""M4 Scout agents: bring new data in. They NEVER touch the internet themselves: every fetch
goes through the tool layer (toolgate, M5), and cards go to the knowledge base (kb /ingest).

Sources so far: hackernews (official Firebase API). TODO(team): github (REST search),
reddit (OAuth, needs a key), producthunt (GraphQL, needs a key): the description needs >= 3
sources and >= 1,500 cards. Add each as another `*_cards` function with the same shape.

Run on a schedule (k8s/base/cronjobs.yaml) or on demand:
    python -m scouts.run --source hn --limit 100 --toolgate http://toolgate:8000 --kb http://kb:8000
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

log = logging.getLogger("scouts")
Fetch = Callable[[str], Awaitable[dict[str, Any]]]
HN = "https://hacker-news.firebaseio.com/v0"
KEYWORDS = re.compile(r"\b(show hn|ask hn|launch|built|tool|app|startup|alternative|wish|looking for)\b", re.IGNORECASE)


def niche_of(text: str) -> list[str]:
    t = text.lower()
    rules = {"education": ("student", "flashcard", "course", "learn", "anki"), "devtools": ("cli", "api", "debug", "logs", "devops", "kubernetes"),
             "health": ("health", "medical", "patient", "symptom"), "finance": ("payment", "invoice", "bank", "budget"),
             "accessibility": ("accessib", "screen reader", "a11y"), "climate": ("carbon", "climate", "energy")}
    tags = [n for n, words in rules.items() if any(w in t for w in words)]
    return tags or ["general"]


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


async def main_async(args: argparse.Namespace) -> int:
    if args.source != "hn":
        log.error("source not implemented yet", extra={"source": args.source})
        return 2
    cards = await hn_cards(toolgate_fetch(args.toolgate), args.limit)
    run = await ingest(args.kb, cards, "hackernews")
    log.info("ingestion run", extra={k: v for k, v in run.items() if k != "dropped_detail"})
    return 0


def cli(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", default="hn")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--toolgate", default="http://toolgate:8000")
    ap.add_argument("--kb", default="http://kb:8000")
    configure_logging("INFO", "scouts")
    return asyncio.run(main_async(ap.parse_args(argv)))


if __name__ == "__main__":
    raise SystemExit(cli())
