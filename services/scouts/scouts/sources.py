"""More scout sources (M4). Each source has a PURE parse function (JSON -> IdeaCard, easy to
test against recorded fixtures) and a crawler that fetches ONLY through the tool layer (M5),
spaces its requests (per-source rate limit) and survives failures.

Sources: github (REST search, official API), devto (Forem API, official, no key).
producthunt and reddit need OAuth keys and the tool layer cannot attach auth headers yet, so
they are reported as skipped instead of failing (see `skip_reason`).
"""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

from idv_common.schemas import IdeaCard, now_iso

from .niche import niche_of

log = logging.getLogger("scouts")
Fetch = Callable[[str], Awaitable[dict[str, Any]]]
Sleep = Callable[[float], Awaitable[None]]

GITHUB_SEARCH = "https://api.github.com/search/repositories"
DEVTO_ARTICLES = "https://dev.to/api/articles"
GITHUB_TOPICS = ["education", "developer-tools", "productivity", "health", "fintech", "accessibility", "climate",
                 "machine-learning", "security", "ecommerce", "games", "chatbot", "automation", "analytics",
                 "note-taking", "open-source-alternative", "saas", "mobile-app", "browser-extension", "data-visualization"]
DEVTO_TAGS = ["showdev", "opensource", "productivity", "startup", "sideproject", "webdev", "ai", "tooling",
              "career", "devops", "beginners", "education", "security", "saas", "learning"]
# polite per-source spacing in seconds (GitHub's unauthenticated search allows 10 requests/minute)
INTERVALS = {"github": 6.5, "devto": 1.5, "hn": 0.0}
KEYED = {"producthunt": "PRODUCTHUNT_TOKEN", "reddit": "REDDIT_TOKEN"}


def _clean(text: str | None) -> str:
    return " ".join(re.sub(r"<[^>]+>", " ", text or "").split())


def _day(ts: str | None) -> str | None:
    return ts[:10] if ts else None


def github_repo_to_card(repo: dict[str, Any], fetched_at: str | None = None) -> IdeaCard | None:
    desc = _clean(repo.get("description"))
    if not repo.get("id") or not desc or repo.get("fork") or repo.get("archived") or repo.get("disabled"):
        return None
    topics = [str(t) for t in repo.get("topics") or []]
    stars = int(repo.get("stargazers_count") or 0)
    name = str(repo.get("name") or repo.get("full_name") or "").strip()
    full = f"{name}. {desc} Topics: {', '.join(topics)}. Language: {repo.get('language') or 'unknown'}."
    return IdeaCard(
        id=f"gh_{repo['id']}", name=name[:120], summary=desc[:200], problem=desc[:500], customer="",
        niche_tags=niche_of(f"{desc} {' '.join(topics)}"), stage="launched" if stars >= 50 else "unknown",
        source="github", url=str(repo.get("html_url") or f"https://github.com/{repo.get('full_name')}"),
        published_at=_day(repo.get("created_at")), fetched_at=fetched_at, text=full[:2000])


def github_cards_from_page(payload: Any, fetched_at: str | None = None) -> list[IdeaCard]:
    items = payload.get("items") if isinstance(payload, dict) else None
    cards = [github_repo_to_card(r, fetched_at) for r in items or [] if isinstance(r, dict)]
    return [c for c in cards if c]


def devto_article_to_card(art: dict[str, Any], fetched_at: str | None = None) -> IdeaCard | None:
    title = _clean(art.get("title"))
    desc = _clean(art.get("description"))
    if not art.get("id") or not title or art.get("type_of") not in (None, "article") or not (desc or len(title) > 30):
        return None
    tags = art.get("tag_list") or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(",") if t.strip()]
    full = f"{title}. {desc} Tags: {', '.join(tags)}."
    return IdeaCard(
        id=f"devto_{art['id']}", name=title[:120], summary=(desc or title)[:200], problem=desc[:500], customer="",
        niche_tags=niche_of(f"{title} {desc} {' '.join(tags)}"), stage="launched" if "showdev" in tags else "unknown",
        source="devto", url=str(art.get("url") or art.get("canonical_url") or ""),
        published_at=_day(art.get("published_at") or art.get("published_timestamp")), fetched_at=fetched_at, text=full[:2000])


def devto_cards_from_page(payload: Any, fetched_at: str | None = None) -> list[IdeaCard]:
    cards = [devto_article_to_card(a, fetched_at) for a in payload or [] if isinstance(a, dict)] if isinstance(payload, list) else []
    return [c for c in cards if c and c.url]


def github_urls(topics: Iterable[str] = GITHUB_TOPICS, pages: int = 2) -> list[str]:
    return [f"{GITHUB_SEARCH}?" + urlencode({"q": f"topic:{t} stars:>=5 archived:false", "sort": "updated", "order": "desc",
                                            "per_page": 100, "page": p}) for t in topics for p in range(1, pages + 1)]


def devto_urls(tags: Iterable[str] = DEVTO_TAGS, pages: int = 3) -> list[str]:
    return [f"{DEVTO_ARTICLES}?" + urlencode({"tag": t, "per_page": 100, "page": p}) for t in tags for p in range(1, pages + 1)]


@dataclass
class SourceReport:
    source: str
    requests: int = 0
    failures: int = 0
    cards: int = 0
    aborted: bool = False
    skipped_reason: str | None = None


async def crawl(source: str, fetch: Fetch, urls: Iterable[str], parse: Callable[[Any], list[IdeaCard]],
                interval: float | None = None, sleep: Sleep = asyncio.sleep,
                max_consecutive_failures: int = 3) -> tuple[list[IdeaCard], SourceReport]:
    """Fetch pages through `fetch` (the tool layer), one at a time, `interval` seconds apart. One failed page is
    logged and skipped; several in a row mean the source is down or limiting us, so stop instead of hammering it."""
    gap = INTERVALS.get(source, 1.0) if interval is None else interval
    rep, cards, seen, streak = SourceReport(source), [], set(), 0
    for n, url in enumerate(urls):
        if n and gap:
            await sleep(gap)
        rep.requests += 1
        try:
            page = parse((await fetch(url)).get("json"))
            streak = 0
        except Exception as exc:
            rep.failures += 1
            streak += 1
            log.warning("page failed", extra={"source": source, "url": url, "error": type(exc).__name__})
            if streak >= max_consecutive_failures:
                rep.aborted = True
                break
            continue
        cards += [c for c in page if c.id not in seen and not seen.add(c.id)]
    rep.cards = len(cards)
    return cards, rep


async def github_cards(fetch: Fetch, topics: Iterable[str] = GITHUB_TOPICS, pages: int = 2, **kw: Any):
    ts = now_iso()
    return await crawl("github", fetch, github_urls(topics, pages), lambda p: github_cards_from_page(p, ts), **kw)


async def devto_cards(fetch: Fetch, tags: Iterable[str] = DEVTO_TAGS, pages: int = 3, **kw: Any):
    ts = now_iso()
    return await crawl("devto", fetch, devto_urls(tags, pages), lambda p: devto_cards_from_page(p, ts), **kw)


def skip_reason(source: str) -> str | None:
    """Why a source cannot run, or None. Keyed sources are skipped without their key."""
    if source in KEYED:
        if not os.environ.get(KEYED[source]):
            return f"{KEYED[source]} not set"
        return "needs an auth header and the tool layer cannot attach one yet (TODO)"
    return None
