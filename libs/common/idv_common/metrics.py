"""Prometheus series shared by every service. Adapted from CivicPulse (app/metrics.py) and
RAHBAR (routes/metrics.py): traffic, latency, in-flight, plus the agent-specific series the
AgenticOps dashboard needs (cost, tokens, fallbacks, blocked injections, cache)."""

from __future__ import annotations

from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram

REGISTRY = CollectorRegistry(auto_describe=True)

HTTP_REQUESTS = Counter(
    "idv_http_requests_total", "HTTP requests", ("service", "method", "route", "status"),
    registry=REGISTRY)
HTTP_LATENCY = Histogram(
    "idv_http_request_seconds", "HTTP request latency", ("service", "route"),
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 10, 30), registry=REGISTRY)
INFLIGHT = Gauge("idv_http_inflight_requests", "Requests being served", ("service",),
                 registry=REGISTRY)

LLM_TOKENS = Counter("idv_llm_tokens_total", "LLM tokens", ("service", "direction"),
                     registry=REGISTRY)
LLM_COST = Counter("idv_llm_cost_usd_total", "Estimated LLM spend in USD", ("service",),
                   registry=REGISTRY)
LLM_FALLBACKS = Counter("idv_llm_fallbacks_total", "Fallbacks to another model, by reason",
                        ("service", "reason"), registry=REGISTRY)
CACHE_LOOKUPS = Counter("idv_cache_lookups_total", "Cache lookups", ("service", "result"),
                        registry=REGISTRY)
INJECTIONS_BLOCKED = Counter("idv_injections_blocked_total", "Injection patterns removed",
                             ("service", "pattern"), registry=REGISTRY)
AGENT_LATENCY = Histogram("idv_agent_step_seconds", "Latency of one agent step",
                          ("service", "agent"),
                          buckets=(0.01, 0.05, 0.1, 0.5, 1, 2, 5, 10, 30, 60), registry=REGISTRY)
VERDICTS = Counter("idv_verdicts_total", "Verdicts issued", ("verdict", "stability"),
                   registry=REGISTRY)
