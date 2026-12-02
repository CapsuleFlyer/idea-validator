"""Split a card's text into overlapping word windows. EVERY chunk keeps its card id
(`<card_id>#c<n>`), so any claim can be traced to a card (Guide section 12: 'splitting text
without keeping the card id' is a listed mistake). Sentence boundaries are respected."""

from __future__ import annotations

import re
from dataclasses import dataclass

_SENT = re.compile(r"(?<=[.!?])\s+")


@dataclass(frozen=True)
class Chunk:
    chunk_id: str
    card_id: str
    text: str


def chunk_card(card_id: str, text: str, size: int = 120, overlap: int = 20) -> list[Chunk]:
    sentences = [s for s in _SENT.split(" ".join((text or "").split())) if s]
    if not sentences:
        return []
    windows: list[list[str]] = []
    current: list[str] = []
    count = 0
    for sentence in sentences:
        words = sentence.split()
        if current and count + len(words) > size:
            windows.append(current)
            tail: list[str] = []
            n = 0
            for prev in reversed(current):         # carry the last `overlap` words forward
                n += len(prev.split())
                if n > overlap:
                    break
                tail.insert(0, prev)
            current, count = tail, sum(len(t.split()) for t in tail)
        current.append(sentence)
        count += len(words)
    windows.append(current)
    return [Chunk(f"{card_id}#c{i}", card_id, " ".join(w)) for i, w in enumerate(windows)]
