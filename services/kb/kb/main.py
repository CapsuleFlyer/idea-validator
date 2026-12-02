from __future__ import annotations

from pathlib import Path

from fastapi import HTTPException
from idv_common.appkit import create_service_app
from idv_common.schemas import IdeaCard

from .config import Settings
from .embedding import OllamaEmbedder
from .index import ChromaVectors, HybridIndex
from .service import IngestRequest, KnowledgeBase, SearchRequest, SearchResponse
from .store import CardStore


def build_kb(s: Settings) -> KnowledgeBase:
    store = CardStore(s.data_dir)
    vectors = embedder = None
    if s.vector_backend == "chroma":
        embedder = OllamaEmbedder(s.ollama_url, s.embed_model, s.embed_timeout_seconds)
        vectors = ChromaVectors(s.chroma_host, s.chroma_port, s.collection, s.embed_model)
    kb = KnowledgeBase(store, HybridIndex(vectors, embedder, s.rrf_k), s.chunk_words, s.chunk_overlap)
    if s.seed_file and not store.cards and Path(s.seed_file).is_file():
        cards = [IdeaCard.model_validate_json(line) for line in Path(s.seed_file).read_text().splitlines() if line.strip()]
        kb.ingest(IngestRequest(cards=cards, source="seed"))
    return kb


def create_app(settings: Settings | None = None, kb: KnowledgeBase | None = None):
    s = settings or Settings()
    base = kb or build_kb(s)

    def ready() -> dict[str, str]:
        n = len(app.state.kb.store.cards)
        return {"cards": "ok" if n >= s.min_cards_ready else f"only {n} cards, need {s.min_cards_ready}: run ingestion"}

    app = create_service_app("kb", log_level=s.log_level, ready=ready)
    app.state.kb = base

    @app.post("/search", response_model=SearchResponse)
    async def search(req: SearchRequest):
        return app.state.kb.search(req)

    @app.post("/ingest")
    async def ingest(req: IngestRequest):
        return app.state.kb.ingest(req)

    @app.get("/cards/{card_id}", response_model=IdeaCard)
    async def card(card_id: str):
        c = app.state.kb.store.cards.get(card_id)
        if c is None:
            raise HTTPException(404, {"error": "not_found", "message": f"card {card_id} does not exist"})
        return c

    @app.get("/cards")
    async def cards(niche: str | None = None, limit: int = 200):
        found = [c for c in app.state.kb.store.cards.values() if not niche or niche in c.niche_tags]
        return {"cards": [c.model_dump() for c in found[: min(limit, 1000)]], "total": len(found)}

    @app.get("/stats")
    async def stats():
        return app.state.kb.freshness()

    return app


def __getattr__(name: str):
    if name == "app":
        return create_app()
    raise AttributeError(name)
