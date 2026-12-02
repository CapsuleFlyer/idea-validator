from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    log_level: str = "INFO"
    data_dir: str = "/data"                 # JSONL snapshot of cards + ingestion runs (a PVC)
    seed_file: str = ""                     # optional JSONL loaded when the snapshot is empty
    vector_backend: str = "none"            # none (keyword only) | chroma
    chroma_host: str = "chroma"
    chroma_port: int = 8000
    collection: str = "idea_cards"
    ollama_url: str = "http://ollama:11434"
    embed_model: str = "nomic-embed-text"
    embed_timeout_seconds: float = 30.0
    chunk_words: int = 120
    chunk_overlap: int = 20
    rrf_k: int = 60
    min_cards_ready: int = 0                # set >0 in the cluster so /ready fails until ingested
