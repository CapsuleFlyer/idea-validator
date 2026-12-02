"""Embeddings through Ollama (adapted from RAHBAR api/app/embedding.py + indexer embed.py).
Documents are embedded with the same model name as queries (the 'pin'); nomic models want
task prefixes."""

from __future__ import annotations

import httpx


class EmbeddingError(Exception):
    pass


def _prefix(model: str, kind: str) -> str:
    if not model.lower().startswith("nomic"):
        return ""
    return "search_query: " if kind == "query" else "search_document: "


class OllamaEmbedder:
    def __init__(self, base_url: str, model: str, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None) -> None:
        self.base_url, self.model, self.timeout, self._transport = base_url.rstrip("/"), model, timeout, transport

    def _embed(self, texts: list[str], kind: str) -> list[list[float]]:
        payload = {"model": self.model, "input": [_prefix(self.model, kind) + t for t in texts]}
        try:
            with httpx.Client(timeout=self.timeout, transport=self._transport) as c:
                r = c.post(f"{self.base_url}/api/embed", json=payload)
                r.raise_for_status()
                vectors = r.json()["embeddings"]
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise EmbeddingError(f"embedding call failed: {type(exc).__name__}") from exc
        if len(vectors) != len(texts) or not all(vectors):
            raise EmbeddingError("embedding backend returned the wrong number of vectors")
        return [[float(x) for x in v] for v in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self._embed([text], "query")[0]

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return self._embed(texts, "document") if texts else []
