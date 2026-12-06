from __future__ import annotations

import asyncio
import json
from pathlib import Path

from scouts.run import niche_of, run_source
from scouts.sources import (
    crawl,
    devto_cards_from_page,
    devto_urls,
    github_cards_from_page,
    github_urls,
    skip_reason,
)

FIX = Path(__file__).parent / "fixtures"
GH = json.loads((FIX / "github_search.fixture.json").read_text())
DEV = json.loads((FIX / "devto_articles.fixture.json").read_text())


def test_github_parse_skips_forks_and_empty_descriptions():
    cards = github_cards_from_page(GH, "2026-12-01T00:00:00Z")
    assert [c.id for c in cards] == ["gh_900001", "gh_900004"]
    c = cards[0]
    assert c.source == "github" and c.url == "https://github.com/fixture-org/fixture-flashcards"
    assert c.stage == "launched" and c.published_at == "2025-08-14" and c.fetched_at == "2026-12-01T00:00:00Z"
    assert "education" in c.niche_tags and "flashcards" in c.text
    assert cards[1].stage == "unknown"
    assert github_cards_from_page({"message": "rate limited"}) == [] and github_cards_from_page(None) == []


def test_devto_parse_handles_list_and_string_tags_and_junk():
    cards = devto_cards_from_page(DEV)
    assert [c.id for c in cards] == ["devto_800001", "devto_800003"]
    assert cards[0].stage == "launched" and cards[0].published_at == "2026-04-03" and cards[0].source == "devto"
    assert "finance" in cards[1].niche_tags
    assert devto_cards_from_page({"error": "x"}) == []


def test_urls_are_only_official_api_hosts_and_paged():
    urls = github_urls(["education"], pages=2) + devto_urls(["showdev"], pages=2)
    assert len(urls) == 4
    assert all(u.startswith(("https://api.github.com/search/repositories?", "https://dev.to/api/articles?")) for u in urls)
    assert "page=2" in urls[1]


def test_niche_rules_unchanged_and_new_ones_use_whole_words():
    assert niche_of("a cli for kubernetes logs") == ["devtools"] and niche_of("pottery") == ["general"]
    assert niche_of("a maid for the air") == ["general"]          # "ai" inside other words must not match
    assert "ai" in niche_of("an LLM powered notes app")


def test_crawl_spaces_requests_and_dedupes():
    sleeps: list[float] = []

    async def sleep(s):
        sleeps.append(s)

    async def fetch(url):
        return {"json": GH}

    cards, rep = asyncio.run(crawl("github", fetch, github_urls(["a"], 3), github_cards_from_page, interval=6.5, sleep=sleep))
    assert sleeps == [6.5, 6.5] and rep.requests == 3 and rep.failures == 0
    assert len(cards) == 2 == rep.cards            # same repos on every page are kept once


def test_crawl_survives_one_failure_and_aborts_after_three():
    calls = {"n": 0}

    async def flaky(url):
        calls["n"] += 1
        if calls["n"] == 2:
            raise RuntimeError("503")
        return {"json": GH}

    async def nosleep(s):
        pass

    cards, rep = asyncio.run(crawl("github", flaky, github_urls(["a"], 3), github_cards_from_page, sleep=nosleep))
    assert rep.failures == 1 and not rep.aborted and len(cards) == 2

    async def down(url):
        raise RuntimeError("down")

    cards, rep = asyncio.run(crawl("devto", down, devto_urls(["a"], 10), devto_cards_from_page, sleep=nosleep))
    assert rep.aborted and rep.requests == 3 and cards == []


def test_keyed_sources_are_skipped_without_a_key(monkeypatch):
    monkeypatch.delenv("REDDIT_TOKEN", raising=False)
    assert skip_reason("reddit") == "REDDIT_TOKEN not set" and skip_reason("github") is None

    async def never(url):
        raise AssertionError("must not fetch")

    cards, rep = asyncio.run(run_source("reddit", never, 50))
    assert cards == [] and rep.skipped_reason
