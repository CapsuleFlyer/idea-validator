"""M5: the single controlled exit to the internet.

Every fetch goes through, in order: URL validation -> domain allow-list -> cache -> robots.txt
-> per-domain rate limit -> request with back-off -> size limit -> SANITISER. Scouts and
agents never see raw fetched text. A NetworkPolicy (k8s/base/networkpolicy.yaml) makes this
the only pod that can reach the internet, so the gate cannot be bypassed from inside the
cluster either.
"""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any
from urllib import robotparser
from urllib.parse import urlsplit

import httpx
from idv_common.guardrails import sanitize
from idv_common.metrics import CACHE_LOOKUPS, INJECTIONS_BLOCKED

from .config import Settings

log = logging.getLogger("toolgate")


class Refused(Exception):
    def __init__(self, code: str, message: str, status: int = 403) -> None:
        super().__init__(message)
        self.code, self.message, self.status = code, message, status


@dataclass
class Fetched:
    url: str
    status: int
    content_type: str
    text: str | None = None
    json: Any = None
    cached: bool = False
    sanitized: list[str] = field(default_factory=list)


def _sanitize_tree(value: Any, hits: list[str]) -> Any:
    """Sanitise every string inside parsed JSON (HN/GitHub/Reddit payloads are JSON)."""
    if isinstance(value, str):
        clean, found = sanitize(value)
        hits.extend(found)
        return clean
    if isinstance(value, list):
        return [_sanitize_tree(v, hits) for v in value]
    if isinstance(value, dict):
        return {k: _sanitize_tree(v, hits) for k, v in value.items()}
    return value


class ToolGate:
    def __init__(self, s: Settings, *, transport: httpx.AsyncBaseTransport | None = None,
                 clock: Callable[[], float] = time.monotonic,
                 sleep: Callable[[float], Awaitable[None]] = asyncio.sleep) -> None:
        self.s = s
        self.allow = {d.strip().lower() for d in s.allow_domains.split(",") if d.strip()}
        self.exempt = {d.strip().lower() for d in s.robots_exempt.split(",") if d.strip()}
        self._transport, self._clock, self._sleep = transport, clock, sleep
        self._cache: dict[str, tuple[float, Fetched]] = {}
        self._next_slot: dict[str, float] = {}
        self._robots: dict[str, robotparser.RobotFileParser | None] = {}
        self._lock = asyncio.Lock()

    # -- steps --------------------------------------------------------------------
    def check_url(self, url: str) -> str:
        p = urlsplit(url)
        if p.scheme != "https":
            raise Refused("bad_scheme", "only https URLs are fetched")
        host = (p.hostname or "").lower()
        try:
            ipaddress.ip_address(host)
            raise Refused("ip_literal", "IP addresses are not allowed (no internal network probing)")
        except ValueError:
            pass
        if host not in self.allow:
            raise Refused("domain_not_allowed", f"{host or 'that host'} is not on the allow-list")
        return host

    async def _robots_allows(self, host: str, url: str, client: httpx.AsyncClient) -> bool:
        if host in self.exempt:
            return True
        if host not in self._robots:
            rp = robotparser.RobotFileParser()
            try:
                r = await client.get(f"https://{host}/robots.txt")
                if r.status_code == 200:
                    rp.parse(r.text.splitlines())
                    self._robots[host] = rp
                elif r.status_code in (401, 403):
                    self._robots[host] = None
                    return False                      # disallowed to everyone: respect it
                else:
                    self._robots[host] = None          # no robots.txt: allowed
            except httpx.HTTPError:
                return False                           # cannot read the rules: do not fetch
        rp = self._robots[host]
        return True if rp is None else rp.can_fetch(self.s.user_agent, url)

    async def _rate_limit(self, host: str) -> None:
        async with self._lock:
            now = self._clock()
            slot = max(self._next_slot.get(host, 0.0), now)
            wait = slot - now
            if wait > self.s.max_wait_seconds:
                raise Refused("rate_limited", f"per-domain rate limit for {host}; retry later", 429)
            self._next_slot[host] = slot + self.s.min_interval_seconds
        if wait > 0:
            await self._sleep(wait)

    # -- entry point --------------------------------------------------------------
    async def fetch(self, url: str) -> Fetched:
        host = self.check_url(url)
        hit = self._cache.get(url)
        if hit and self._clock() - hit[0] < self.s.cache_ttl_seconds:
            CACHE_LOOKUPS.labels("toolgate", "hit").inc()
            return Fetched(**{**hit[1].__dict__, "cached": True})
        CACHE_LOOKUPS.labels("toolgate", "miss").inc()

        headers = {"User-Agent": self.s.user_agent, "Accept": "application/json, text/html;q=0.8"}
        async with httpx.AsyncClient(timeout=self.s.timeout_seconds, headers=headers,
                                     transport=self._transport, follow_redirects=False) as client:
            if not await self._robots_allows(host, url, client):
                raise Refused("robots_disallow", f"robots.txt does not allow fetching {url}")
            response = None
            for attempt in range(self.s.max_retries + 1):
                await self._rate_limit(host)
                try:
                    response = await client.get(url)
                except httpx.HTTPError as exc:
                    if attempt == self.s.max_retries:
                        raise Refused("upstream_error", f"fetch failed: {type(exc).__name__}", 502) from exc
                    await self._sleep(2 ** attempt)
                    continue
                if response.status_code in (429, 500, 502, 503, 504) and attempt < self.s.max_retries:
                    try:
                        delay = min(float(response.headers.get("retry-after", 2 ** attempt)), self.s.max_wait_seconds)
                    except ValueError:
                        delay = 2 ** attempt
                    await self._sleep(delay)         # back-off on errors (Guide section 5)
                    continue
                break
        assert response is not None
        if response.status_code >= 400:
            raise Refused("upstream_status", f"upstream returned HTTP {response.status_code}", 502)
        if len(response.content) > self.s.max_bytes:
            raise Refused("too_large", "response exceeds the size limit", 413)

        ctype = response.headers.get("content-type", "")
        hits: list[str] = []
        out = Fetched(url=url, status=response.status_code, content_type=ctype)
        if "json" in ctype:
            try:
                out.json = _sanitize_tree(response.json(), hits)
            except json.JSONDecodeError:
                out.text, found = sanitize(response.text)
                hits.extend(found)
        else:
            out.text, found = sanitize(response.text)
            hits.extend(found)
        out.sanitized = sorted(set(hits))
        for name in out.sanitized:
            INJECTIONS_BLOCKED.labels("toolgate", name).inc()
        if out.sanitized:
            log.warning("injection-like text removed from fetched content",
                        extra={"url": url, "patterns": out.sanitized})
        self._cache[url] = (self._clock(), out)
        return out
