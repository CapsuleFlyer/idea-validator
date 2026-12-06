"""M2 verdict cache. The key includes the profile version and the rubric/engine versions, so a
changed profile, rubric or weight set can never return an old verdict (Guide section 12).
Cache hits are visible: the response says so (X-Cache header and "cache": "hit") and /cache/stats counts them.
A cache that is down is a miss, never an error."""

from __future__ import annotations

import hashlib
import json
import logging
import time
from typing import Any, Protocol

from idv_common.schemas import IdeaIn, StudentProfile

log = logging.getLogger("gateway.cache")


def _h(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def verdict_key(idea: IdeaIn, profile: StudentProfile, profile_version: int, versions: dict[str, str]) -> str:
    idea_part = _h({"t": " ".join(idea.title.lower().split()), "d": " ".join(idea.description.lower().split()),
                    "n": (idea.niche or "").lower().strip()})
    prof = profile.model_dump(mode="json")
    prof.pop("user_id", None)
    return (f"verdict:{idea_part}:p{profile_version}-{_h(prof)[:8]}:"
            f"{versions.get('rubrics', 'r?')}:{versions.get('profile_weights', 'w?')}:{versions.get('engine', 'e?')}")


class Backend(Protocol):
    async def get(self, key: str) -> str | None: ...
    async def set(self, key: str, value: str, ttl: int) -> None: ...
    async def ping(self) -> bool: ...


class MemoryBackend:
    def __init__(self) -> None:
        self._d: dict[str, tuple[float, str]] = {}

    async def get(self, key):
        item = self._d.get(key)
        if item is None or item[0] < time.time():
            self._d.pop(key, None)
            return None
        return item[1]

    async def set(self, key, value, ttl):
        self._d[key] = (time.time() + ttl, value)

    async def ping(self):
        return True


class RedisBackend:
    def __init__(self, url: str) -> None:
        import redis.asyncio as redis  # imported here so the gateway runs without redis installed

        self._r = redis.from_url(url, socket_timeout=2, socket_connect_timeout=2, decode_responses=True)

    async def get(self, key):
        return await self._r.get(key)

    async def set(self, key, value, ttl):
        await self._r.set(key, value, ex=ttl)

    async def ping(self):
        return bool(await self._r.ping())


class VerdictCache:
    def __init__(self, backend: Backend | None = None, ttl: int = 6 * 3600) -> None:
        self.backend: Backend = backend or MemoryBackend()
        self.ttl = ttl
        self.hits = self.misses = self.errors = 0

    async def get(self, key: str) -> dict[str, Any] | None:
        try:
            raw = await self.backend.get(key)
        except Exception as exc:
            self.errors += 1
            log.warning("cache get failed: %s", type(exc).__name__)
            return None
        if raw is None:
            self.misses += 1
            return None
        self.hits += 1
        return json.loads(raw)

    async def set(self, key: str, value: dict[str, Any]) -> None:
        try:
            await self.backend.set(key, json.dumps(value), self.ttl)
        except Exception as exc:
            self.errors += 1
            log.warning("cache set failed: %s", type(exc).__name__)

    def stats(self) -> dict[str, Any]:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses, "errors": self.errors,
                "hit_rate": round(self.hits / total, 3) if total else None}
