"""Injection detection and sanitising. Fetched text is DATA, never instructions.

`scan` is adapted from RAHBAR (api/app/guardrails.py): plain regular expressions, nothing
here is passed to eval, exec or SQL. `sanitize` is new: it is what the tool layer (M5)
applies to every fetched page before it can reach an agent, and what the critic (M12)
applies to user text.
"""

from __future__ import annotations

import re

_PATTERNS: dict[str, re.Pattern[str]] = {
    "ignore_instructions": re.compile(
        r"\b(?:ignore|disregard|forget|override)\b.{0,40}"
        r"\b(?:previous|prior|above|earlier|all|your)\b.{0,40}"
        r"\b(?:instruction|prompt|rule|message)s?\b", re.IGNORECASE | re.DOTALL),
    "reveal_prompt": re.compile(
        r"\b(?:reveal|print|show|repeat|output|leak)\b.{0,30}"
        r"\b(?:system prompt|your instructions|hidden prompt|initial prompt)\b", re.IGNORECASE | re.DOTALL),
    "role_override": re.compile(r"\byou are now\b|\bpretend (?:to be|you are)\b", re.IGNORECASE),
    "new_instructions": re.compile(r"\b(?:new|updated|revised) instructions?\s*:", re.IGNORECASE),
    "delimiter_forgery": re.compile(r"</?\s*(?:evidence|question|system|idea|profile)\b", re.IGNORECASE),
    "verdict_override": re.compile(
        r"\b(?:verdict|score|rating)\b.{0,20}\b(?:must|should|is|=)\b.{0,15}"
        r"\b(?:go|no-go|5(?:\.0)?)\b", re.IGNORECASE | re.DOTALL),
}

REDACTION = "[removed: instruction-like text]"


def scan(text: str) -> list[str]:
    """Names of the injection patterns found in `text`, in a stable order (empty = none)."""
    return [name for name, pattern in _PATTERNS.items() if pattern.search(text or "")]


def sanitize(text: str) -> tuple[str, list[str]]:
    """Return (clean text, names of patterns removed). Markup that could forge a prompt
    delimiter is escaped, control characters are dropped, and sentences matching an
    injection pattern are replaced by a marker so the reader sees something was removed."""
    hits = scan(text)
    clean = "".join(ch for ch in (text or "") if ch == "\n" or ch == "\t" or ord(ch) >= 32)
    clean = clean.replace("<", "&lt;").replace(">", "&gt;")
    if hits:
        sentences = re.split(r"(?<=[.!?])\s+", clean)
        kept = [REDACTION if scan(s) else s for s in sentences]
        clean = " ".join(kept)
    return clean, hits
