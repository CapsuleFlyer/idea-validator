"""LLM client used by the scorer, the agents and the critic. One interface, three backends:

  * StubLLM         deterministic, no network: every unit test and CI run uses this;
  * OpenAICompatLLM any OpenAI-compatible server: Groq's free tier (hosted), or the
                    fine-tuned model served by llama.cpp / Ollama in its own container.

Adapted from RAHBAR (api/app/providers/llm/hosted.py): the key comes from the environment
(a Kubernetes Secret) and never appears in a log or an error message; a 429 is normal on a
free tier, so we wait (Retry-After when sent) and retry inside ONE total time budget.
"""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Protocol

import httpx

RETRYABLE_STATUS = frozenset({429, 500, 502, 503, 504})


class LLMError(Exception):
    """Transport/HTTP failure or an unusable body. The caller retries or falls back."""


@dataclass
class LLMResult:
    text: str
    tokens_in: int = 0
    tokens_out: int = 0
    model: str = ""
    latency_ms: int = 0
    cost_usd: float = 0.0


class LLMClient(Protocol):
    name: str

    async def complete_json(self, system: str, user: str, *, temperature: float = 0.0) -> LLMResult:
        ...


_FENCE = re.compile(r"^```(?:json)?\s*|\s*```$", re.IGNORECASE)


def parse_json(text: str) -> dict:
    """Parse a model reply that should be a JSON object. Raises LLMError when it is not."""
    cleaned = _FENCE.sub("", (text or "").strip())
    try:
        value = json.loads(cleaned)
    except json.JSONDecodeError as exc:
        raise LLMError(f"model reply is not JSON: {exc.msg}") from exc
    if not isinstance(value, dict):
        raise LLMError("model reply is JSON but not an object")
    return value


class StubLLM:
    """Deterministic fake. `responder(system, user)` returns the reply text; by default an
    empty JSON object, which downstream schema validation will reject (useful in tests)."""

    name = "stub"

    def __init__(self, responder: Callable[[str, str], str] | None = None) -> None:
        self.responder = responder or (lambda system, user: "{}")
        self.calls: list[tuple[str, str]] = []

    async def complete_json(self, system: str, user: str, *, temperature: float = 0.0) -> LLMResult:
        self.calls.append((system, user))
        text = self.responder(system, user)
        return LLMResult(text=text, tokens_in=len(system.split()) + len(user.split()),
                         tokens_out=len(text.split()), model="stub")


class OpenAICompatLLM:
    def __init__(
        self,
        base_url: str,
        model: str,
        api_key: str | None = None,
        *,
        name: str = "hosted",
        timeout: float = 30.0,
        max_retries: int = 2,
        retry_max_wait: float = 8.0,
        max_concurrency: int = 0,
        reasoning_effort: str = "",
        max_tokens: int = 0,
        usd_per_mtok_in: float = 0.0,
        usd_per_mtok_out: float = 0.0,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Callable[[float], object] | None = None,
    ) -> None:
        self.name = name
        self.base_url = base_url.rstrip("/")
        self.model = model
        self._key = api_key
        self.timeout = timeout
        self.max_retries = max_retries
        self.retry_max_wait = retry_max_wait
        self._in, self._out = usd_per_mtok_in, usd_per_mtok_out
        self._transport = transport
        self._sleep = sleep
        self.reasoning_effort = reasoning_effort
        self.max_tokens = max_tokens
        # 0 = unlimited. A free hosted tier rate-limits bursts (429), so the scorer can cap in-flight calls.
        import asyncio

        self._gate = asyncio.Semaphore(max_concurrency) if max_concurrency > 0 else None

    async def _wait(self, seconds: float) -> None:
        if self._sleep is not None:
            self._sleep(seconds)
            return
        import asyncio

        await asyncio.sleep(seconds)

    async def complete_json(self, system: str, user: str, *, temperature: float = 0.0) -> LLMResult:
        if self._gate is None:
            return await self._complete_json(system, user, temperature=temperature)
        async with self._gate:
            return await self._complete_json(system, user, temperature=temperature)

    async def _complete_json(self, system: str, user: str, *, temperature: float = 0.0) -> LLMResult:
        if not self.base_url:
            raise LLMError("LLM base URL is not set")
        headers = {"Authorization": f"Bearer {self._key}"} if self._key else {}
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
            "temperature": temperature,
            "response_format": {"type": "json_object"},
        }
        if self.max_tokens:                # a hosted tier counts the allowed reply size against its per-minute token cap
            payload["max_tokens"] = self.max_tokens
        if self.reasoning_effort:          # e.g. "low": fewer hidden reasoning tokens per call (gpt-oss on Groq)
            payload["reasoning_effort"] = self.reasoning_effort
        started = time.monotonic()
        attempt = 0
        while True:
            remaining = max(self.timeout - (time.monotonic() - started), 1.0)
            try:
                async with httpx.AsyncClient(timeout=remaining, transport=self._transport) as c:
                    response = await c.post(f"{self.base_url}/chat/completions",
                                            json=payload, headers=headers)
                    response.raise_for_status()
                    body = response.json()
                    content = body["choices"][0]["message"]["content"]
                break
            except httpx.HTTPStatusError as exc:   # never include request headers (the key)
                status = exc.response.status_code
                delay = self._retry_delay(exc.response, attempt, started)
                if status in RETRYABLE_STATUS and attempt < self.max_retries and delay is not None:
                    await self._wait(delay)
                    attempt += 1
                    continue
                try:                       # the provider's own explanation (never the request, so never the key)
                    detail = str(exc.response.json().get("error", {}).get("message", ""))[:200]
                except Exception:
                    detail = ""
                raise LLMError(f"{self.name} call failed: HTTP {status}"
                               f"{f' after {attempt} retries' if attempt else ''}"
                               f"{f': {detail}' if detail else ''}") from exc
            except (httpx.HTTPError, KeyError, IndexError, ValueError, TypeError) as exc:
                raise LLMError(f"{self.name} call failed: {type(exc).__name__}") from exc
        usage = body.get("usage") or {}
        t_in, t_out = int(usage.get("prompt_tokens") or 0), int(usage.get("completion_tokens") or 0)
        return LLMResult(
            text=content, tokens_in=t_in, tokens_out=t_out, model=self.model,
            latency_ms=int((time.monotonic() - started) * 1000),
            cost_usd=(t_in * self._in + t_out * self._out) / 1_000_000)

    def _retry_delay(self, response: httpx.Response, attempt: int, started: float) -> float | None:
        try:
            asked: float | None = max(0.0, float(response.headers["retry-after"]))
        except (KeyError, ValueError):
            asked = None
        delay = asked if asked is not None else float(2 ** attempt)
        if delay > self.retry_max_wait or (time.monotonic() - started) + delay >= self.timeout:
            return None
        return delay
