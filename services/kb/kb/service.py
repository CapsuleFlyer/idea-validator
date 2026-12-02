from __future__ import annotations

import logging
from datetime import UTC, datetime

from idv_common.schemas import EvidenceItem, IdeaCard, now_iso
from pydantic import BaseModel, Field

from .chunk import chunk_card
from .index import HybridIndex
from .store import CardStore

log = logging.getLogger("kb")


class SearchRequest(BaseModel):
    query: str = Field(min_length=2, max_length=500)
    k: int = Field(8, ge=1, le=30)
    niche: str | None = None
    source: str | None = None
    date_from: str | None = None
    date_to: str | None = None


class SearchResponse(BaseModel):
    items: list[EvidenceItem]
    n_sources: int           # distinct cards ("independent sources")
    n_platforms: int         # distinct platforms among them
    empty_reason: str | None = None


class IngestRequest(BaseModel):
    cards: list[IdeaCard]
    source: str = "manual"


class KnowledgeBase:
    def __init__(self, store: CardStore, index: HybridIndex, chunk_words: int = 120, overlap: int = 20) -> None:
        self.store, self.index, self.chunk_words, self.overlap = store, index, chunk_words, overlap
        for card in store.cards.values():            # rebuild the keyword side from the snapshot
            self.index.add(card, self._chunks(card), embed=False)

    def _chunks(self, card: IdeaCard):
        return chunk_card(card.id, f"{card.summary}. {card.problem} {card.text}".strip(),
                          self.chunk_words, self.overlap)

    def ingest(self, req: IngestRequest) -> dict:
        result = self.store.add(req.cards)
        for card in result["added"]:
            self.index.add(card, self._chunks(card))
        run = self.store.log_run(req.source, len(result["added"]), len(result["dropped"]))
        return {**run, "dropped_detail": [{"id": i, "reason": r} for i, r in result["dropped"]]}

    def search(self, req: SearchRequest) -> SearchResponse:
        allowed_cards = self.store.filter_ids(req.niche, req.source, req.date_from, req.date_to)
        allowed = {cid for cid, d in self.index.docs.items() if d.card.id in allowed_cards}
        if not allowed:
            return SearchResponse(items=[], n_sources=0, n_platforms=0,
                                  empty_reason="no cards match the filters")
        hits = self.index.search(req.query, req.k, allowed)
        seen: set[str] = set()
        items: list[EvidenceItem] = []
        for h in hits:                                   # one best chunk per card
            if h.card.id in seen:
                continue
            seen.add(h.card.id)
            items.append(EvidenceItem(
                evidence_id=h.chunk.chunk_id, card_id=h.card.id, quote=h.chunk.text[:400],
                source=h.card.source, url=h.card.url, retrieved_at=now_iso(), score=round(h.score, 4),
                name=h.card.name, stage=h.card.stage, funding_usd=h.card.funding_usd,
                published_at=h.card.published_at))
        return SearchResponse(items=items, n_sources=len(items),
                              n_platforms=len({i.source for i in items}),
                              empty_reason=None if items else "no chunk matched the query")

    def freshness(self) -> dict:
        s = self.store.stats()
        age_days = None
        if s["latest_fetch"]:
            latest = datetime.fromisoformat(s["latest_fetch"].replace("Z", "+00:00"))
            age_days = round((datetime.now(UTC) - latest).total_seconds() / 86400, 2)
        return {**s, "freshness_age_days": age_days, "chunks": len(self.index.docs)}
