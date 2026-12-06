from __future__ import annotations

import asyncio

from gateway.cache import MemoryBackend, VerdictCache, verdict_key
from idv_common.schemas import IdeaIn, StudentProfile

IDEA = IdeaIn(title="SlideCards", description="A web app that turns lecture slides into flashcards")
V = {"rubrics": "r1", "profile_weights": "w1", "engine": "m11@v1"}


def key(idea=IDEA, profile=None, pv=1, versions=V):
    return verdict_key(idea, profile or StudentProfile(skills=["python"]), pv, versions)


def test_key_changes_with_profile_version_rubric_and_weights():
    base = key()
    assert key() == base
    assert key(pv=2) != base                                           # the profile was saved again
    assert key(profile=StudentProfile(skills=["go"])) != base          # the profile content changed
    assert key(versions={**V, "rubrics": "r2"}) != base                # rubrics changed
    assert key(versions={**V, "profile_weights": "w2"}) != base        # weights changed
    assert key(versions={**V, "engine": "m11@v2"}) != base


def test_key_ignores_case_spacing_and_user_id():
    other = IdeaIn(title="  slidecards ", description="a WEB app that  turns lecture slides into flashcards")
    assert key(other) == key()
    assert key(profile=StudentProfile(user_id="u_9", skills=["python"])) == key()
    assert key(IdeaIn(title="Other idea", description="A different thing entirely here")) != key()


def test_hits_and_misses_are_counted():
    async def go():
        c = VerdictCache(MemoryBackend())
        assert await c.get("k") is None
        await c.set("k", {"verdict": {"verdict": "GO"}})
        assert (await c.get("k"))["verdict"]["verdict"] == "GO"
        return c.stats()

    assert asyncio.run(go()) == {"hits": 1, "misses": 1, "errors": 0, "hit_rate": 0.5}


def test_entries_expire():
    async def go():
        c = VerdictCache(MemoryBackend(), ttl=-1)
        await c.set("k", {"a": 1})
        return await c.get("k")

    assert asyncio.run(go()) is None


def test_a_broken_cache_is_a_miss_not_an_error():
    class Down:
        async def get(self, key):
            raise ConnectionError("redis is down")

        async def set(self, key, value, ttl):
            raise ConnectionError("redis is down")

        async def ping(self):
            return False

    async def go():
        c = VerdictCache(Down())
        await c.set("k", {"a": 1})
        return await c.get("k"), c.stats()

    got, stats = asyncio.run(go())
    assert got is None and stats["errors"] == 2
