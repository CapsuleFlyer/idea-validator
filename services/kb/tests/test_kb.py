from __future__ import annotations

from pathlib import Path

import pytest
from httpx import ASGITransport, AsyncClient
from idv_common.schemas import IdeaCard
from kb.chunk import chunk_card
from kb.config import Settings
from kb.index import ChromaVectors, HybridIndex
from kb.main import build_kb, create_app
from kb.service import IngestRequest, KnowledgeBase, SearchRequest
from kb.store import CardStore

SEED = str(Path(__file__).parents[1] / "data" / "seed_cards.jsonl")


def card(i, name=None, text="a tool for flashcards", source="github", url=None, niche="education", published="2026-05-01"):
    return IdeaCard(id=f"c{i}", name=name or f"Thing {i}", summary=text, source=source, url=url or f"https://x.invalid/{i}",
                    niche_tags=[niche], published_at=published, text=text)


@pytest.fixture
def kb(tmp_path):
    return build_kb(Settings(data_dir=str(tmp_path), seed_file=SEED))


def test_chunks_keep_their_card_id_and_overlap():
    text = " ".join(f"Sentence number {i} has some words in it." for i in range(40))
    chunks = chunk_card("card_9", text, size=30, overlap=10)
    assert len(chunks) > 3
    assert all(c.chunk_id.startswith("card_9#c") and c.card_id == "card_9" for c in chunks)
    assert len({c.chunk_id for c in chunks}) == len(chunks)
    assert chunk_card("x", "") == []


def test_ingest_is_repeatable_without_duplicates(tmp_path):
    kb = KnowledgeBase(CardStore(str(tmp_path)), HybridIndex())
    first = kb.ingest(IngestRequest(cards=[card(1), card(2, url="https://x.invalid/2")]))
    again = kb.ingest(IngestRequest(cards=[card(1), card(2, url="https://x.invalid/2/")]))   # trailing slash
    assert first["added"] == 2 and again["added"] == 0 and again["dropped"] == 2
    assert len(kb.store.cards) == 2


def test_dedupe_by_name_within_a_source_and_empty_text_dropped(tmp_path):
    kb = KnowledgeBase(CardStore(str(tmp_path)), HybridIndex())
    r = kb.ingest(IngestRequest(cards=[card(1, name="Same Name"), card(2, name="same-name", url="https://other.invalid/9"),
                                       IdeaCard(id="e", name="Empty", summary="", source="github", url="https://e.invalid")]))
    assert r["added"] == 1
    reasons = {d["reason"] for d in r["dropped_detail"]}
    assert "empty text" in reasons and any(x.startswith("duplicate") for x in reasons)


def test_snapshot_survives_restart(tmp_path):
    kb1 = KnowledgeBase(CardStore(str(tmp_path)), HybridIndex())
    kb1.ingest(IngestRequest(cards=[card(1, text="turn slides into flashcards")]))
    kb2 = KnowledgeBase(CardStore(str(tmp_path)), HybridIndex())
    assert len(kb2.store.cards) == 1
    assert kb2.search(SearchRequest(query="flashcards")).items


def test_search_returns_evidence_with_ids_and_counts(kb):
    r = kb.search(SearchRequest(query="flashcards from lecture slides", k=8))
    assert r.items and all(i.evidence_id.startswith(i.card_id + "#c") for i in r.items)
    assert r.n_sources == len(r.items) and r.n_platforms >= 2
    assert r.items[0].source in {"hackernews", "reddit", "github", "producthunt"}


def test_one_item_per_card(kb):
    r = kb.search(SearchRequest(query="slides flashcards anki students", k=20))
    assert len({i.card_id for i in r.items}) == len(r.items)


def test_filters_apply_before_ranking(kb):
    only_reddit = kb.search(SearchRequest(query="flashcards", source="reddit"))
    assert only_reddit.items and {i.source for i in only_reddit.items} == {"reddit"}
    niche = kb.search(SearchRequest(query="shuttle", niche="campus"))
    assert niche.items and all(kb.store.cards[i.card_id].niche_tags == ["campus"] for i in niche.items)
    recent = kb.search(SearchRequest(query="flashcards", date_from="2026-06-01"))
    assert all(kb.store.cards[i.card_id].published_at >= "2026-06-01" for i in recent.items)


def test_thin_niche_has_few_sources(kb):
    r = kb.search(SearchRequest(query="glaze recipes pottery", k=8, niche="pottery"))
    assert r.n_sources == 1 and r.n_platforms == 1


def test_no_match_says_why(kb):
    r = kb.search(SearchRequest(query="zzzzqqq", k=5))
    assert not r.items and r.empty_reason
    r2 = kb.search(SearchRequest(query="flashcards", niche="no-such-niche"))
    assert r2.empty_reason == "no cards match the filters"


class FakeEmbedder:
    """Hash-style 8-d vectors so the hybrid path runs without Ollama."""
    def _v(self, t):
        v = [0.0] * 8
        for w in t.lower().split():
            v[sum(map(ord, w)) % 8] += 1
        return v
    def embed_query(self, t): return self._v(t)
    def embed_documents(self, ts): return [self._v(t) for t in ts]


class FakeCollection:
    def __init__(self): self.rows = {}
    def upsert(self, ids, embeddings, documents, metadatas):
        for i, e in zip(ids, embeddings): self.rows[i] = e
    def query(self, query_embeddings, n_results, where, include):
        q = query_embeddings[0]
        def cos(a, b):
            import math
            n = math.sqrt(sum(x*x for x in a)) * math.sqrt(sum(y*y for y in b))
            return sum(x*y for x, y in zip(a, b)) / n if n else 0
        ranked = sorted(self.rows.items(), key=lambda kv: -cos(q, kv[1]))[:n_results]
        return {"ids": [[i for i, _ in ranked]], "distances": [[1 - cos(q, v) for _, v in ranked]]}
    def count(self): return len(self.rows)


class FakeChroma:
    def __init__(self): self.c = FakeCollection()
    def get_or_create_collection(self, name, metadata): return self.c


def test_hybrid_search_uses_the_vector_side(tmp_path):
    vectors = ChromaVectors("h", 1, "c", "m", client=FakeChroma())
    kb = KnowledgeBase(CardStore(str(tmp_path)), HybridIndex(vectors, FakeEmbedder()))
    kb.ingest(IngestRequest(cards=[card(1, text="flashcards from slides"), card(2, text="glaze recipes for potters", niche="pottery")]))
    assert vectors.count() >= 2
    assert kb.search(SearchRequest(query="flashcards slides")).items[0].card_id == "c1"


async def test_http_surface(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path), seed_file=SEED))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        assert (await c.get("/ready")).status_code == 200
        r = await c.post("/search", json={"query": "flashcards", "k": 5})
        assert r.status_code == 200 and r.json()["items"]
        assert (await c.get("/cards/seed_000")).json()["id"] == "seed_000"
        assert (await c.get("/cards/nope")).status_code == 404
        stats = (await c.get("/stats")).json()
        assert stats["cards"] == 27 or stats["cards"] > 20
        assert (await c.post("/search", json={"query": "x"})).status_code == 400


async def test_not_ready_until_enough_cards(tmp_path):
    app = create_app(Settings(data_dir=str(tmp_path), min_cards_ready=5))
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.get("/ready")
        assert r.status_code == 503 and "cards" in r.json()["failed"]
