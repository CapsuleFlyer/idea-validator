from __future__ import annotations

import asyncio

from scouts.run import hn_cards, hn_item_to_card, niche_of

ITEMS = {
    1: {"id": 1, "type": "story", "title": "Show HN: SlideCards turns slides into flashcards", "text": "Students hate <b>manual</b> flashcards.", "time": 1780000000},
    2: {"id": 2, "type": "story", "title": "Dead one", "dead": True},
    3: {"id": 3, "type": "comment", "title": "x"},
    4: {"id": 4, "type": "story", "title": "Weather", "text": ""},
}


async def fake_fetch(url):
    if url.endswith("showstories.json"):
        return {"json": [1, 2, 3, 4, 5]}
    i = int(url.rsplit("/", 1)[1].split(".")[0])
    if i == 5:
        raise RuntimeError("boom")
    return {"json": ITEMS[i]}


def test_scout_makes_cards_skips_junk_and_survives_a_failing_item():
    cards = asyncio.run(hn_cards(fake_fetch, 10))
    assert [c.id for c in cards] == ["hn_1"]
    c = cards[0]
    assert c.source == "hackernews" and c.url.endswith("item?id=1") and "<b>" not in c.text and c.niche_tags == ["education"]
    assert c.stage == "launched" and c.published_at


def test_niche_rules():
    assert niche_of("a cli for kubernetes logs") == ["devtools"] and niche_of("pottery") == ["general"]


def test_empty_title_dropped():
    assert hn_item_to_card({"id": 9, "title": ""}) is None
