"""The searchable index: keyword (BM25) + optional vector, fused with reciprocal-rank fusion,
then a light rerank. Filters by date, source and niche apply BEFORE ranking.

Vector backends: Chroma over HTTP (from RAHBAR api/app/retrieval/chroma.py) or none. With
no vector backend the service still works (keyword only), which is what unit tests, CI and a
first end-to-end run on Kubernetes use.
"""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, Protocol

from idv_common.schemas import IdeaCard

from .chunk import Chunk

_TOKEN = re.compile(r"[a-z0-9][a-z0-9+#.-]*")
_STOP = frozenset(["a", "an", "and", "are", "as", "at", "be", "by", "for", "from", "has", "have", "in", "is", "it", "its", "of", "on", "or", "that", "the", "this", "to", "was", "with", "your", "you"])


def tokenize(text: str) -> list[str]:
    return [t for t in _TOKEN.findall(text.lower()) if t not in _STOP]


class VectorStore(Protocol):
    def add(self, chunks: list[Chunk], vectors: list[list[float]], meta: list[dict[str, Any]]) -> None: ...
    def query(self, vector: list[float], k: int, where: dict[str, Any] | None) -> list[tuple[str, float]]: ...
    def count(self) -> int: ...


class ChromaVectors:
    """Writes/reads one Chroma collection. kb is the ONLY writer (single-writer rule)."""

    def __init__(self, host: str, port: int, collection: str, embed_model: str, client: Any | None = None) -> None:
        if client is None:
            import chromadb
            from chromadb.config import Settings as ChromaSettings

            client = chromadb.HttpClient(host=host, port=port,
                                         settings=ChromaSettings(anonymized_telemetry=False))
        self.client = client
        self.col = client.get_or_create_collection(
            collection, metadata={"hnsw:space": "cosine", "embed_model": embed_model})

    def add(self, chunks, vectors, meta) -> None:
        for i in range(0, len(chunks), 100):
            sl = slice(i, i + 100)
            self.col.upsert(ids=[c.chunk_id for c in chunks[sl]], embeddings=vectors[sl],
                            documents=[c.text for c in chunks[sl]], metadatas=meta[sl])

    def query(self, vector, k, where):
        res = self.col.query(query_embeddings=[vector], n_results=k, where=where or None,
                             include=["distances"])
        ids = (res.get("ids") or [[]])[0]
        dist = (res.get("distances") or [[]])[0]
        return [(i, 1.0 - float(d)) for i, d in zip(ids, dist)]       # cosine distance -> similarity

    def count(self) -> int:
        return int(self.col.count())


@dataclass
class _Doc:
    chunk: Chunk
    tokens: list[str]
    card: IdeaCard


@dataclass
class Hit:
    chunk: Chunk
    card: IdeaCard
    score: float
    parts: dict[str, float] = field(default_factory=dict)


class HybridIndex:
    def __init__(self, vectors: VectorStore | None = None, embedder: Any | None = None, rrf_k: int = 60) -> None:
        self.docs: dict[str, _Doc] = {}
        self.df: Counter[str] = Counter()
        self.total_len = 0
        self.vectors, self.embedder, self.rrf_k = vectors, embedder, rrf_k

    # -- writing ---------------------------------------------------------------------
    def add(self, card: IdeaCard, chunks: list[Chunk], *, embed: bool = True) -> None:
        """Index a card's chunks. `embed=False` rebuilds only the keyword side (used at start-up,
        when the vectors are already in Chroma)."""
        for ch in chunks:
            if ch.chunk_id in self.docs:
                continue
            toks = tokenize(f"{card.name} {ch.text}")
            self.docs[ch.chunk_id] = _Doc(ch, toks, card)
            self.total_len += len(toks)
            self.df.update(set(toks))
        if embed and self.vectors is not None and self.embedder is not None and chunks:
            vecs = self.embedder.embed_documents([c.text for c in chunks])
            meta = [{"card_id": card.id, "source": card.source, "niche": ",".join(card.niche_tags),
                     "published": card.published_at or ""} for _ in chunks]
            self.vectors.add(chunks, vecs, meta)

    # -- reading ---------------------------------------------------------------------
    def _bm25(self, q: list[str], allowed: set[str]) -> dict[str, float]:
        n = max(len(self.docs), 1)
        avg = (self.total_len / n) or 1.0
        out: dict[str, float] = {}
        for cid in allowed:
            d = self.docs[cid]
            tf = Counter(d.tokens)
            s = 0.0
            for term in q:
                if tf[term]:
                    idf = math.log(1 + (n - self.df[term] + 0.5) / (self.df[term] + 0.5))
                    s += idf * tf[term] * 2.2 / (tf[term] + 1.2 * (0.25 + 0.75 * len(d.tokens) / avg))
            if s > 0:
                out[cid] = s
        return out

    def search(self, query: str, k: int, allowed: set[str]) -> list[Hit]:
        q = tokenize(query)
        kw = self._bm25(q, allowed)
        kw_rank = {cid: r for r, (cid, _) in enumerate(sorted(kw.items(), key=lambda x: -x[1]))}
        vec_rank: dict[str, int] = {}
        if self.vectors is not None and self.embedder is not None:
            qv = self.embedder.embed_query(query)
            hits = [(i, s) for i, s in self.vectors.query(qv, k * 4, None) if i in allowed]
            vec_rank = {cid: r for r, (cid, _) in enumerate(hits)}
        fused: dict[str, float] = defaultdict(float)
        for ranks in (kw_rank, vec_rank):
            for cid, r in ranks.items():
                fused[cid] += 1.0 / (self.rrf_k + r + 1)
        hits_out = []
        for cid, s in fused.items():
            d = self.docs[cid]
            overlap = len(set(q) & set(tokenize(d.card.name))) / (len(set(q)) or 1)
            hits_out.append(Hit(d.chunk, d.card, s + 0.002 * overlap,          # rerank: title match
                                {"keyword": kw.get(cid, 0.0), "rrf": s}))
        hits_out.sort(key=lambda h: -h.score)
        return hits_out[:k]
