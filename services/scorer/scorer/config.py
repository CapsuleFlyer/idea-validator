from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    log_level: str = "INFO"
    rubrics_dir: str = "/rubrics"
    # stub = deterministic heuristic, no model (CI, dev). finetuned = our LoRA model in its own
    # container. hosted = Groq free tier. The chain is: primary -> retry once -> fallback.
    scorer_provider: str = "stub"
    scorer_fallback: str = "hosted"           # hosted | none
    finetuned_url: str = "http://model-server:8080/v1"
    finetuned_model: str = "scorer-lora"
    finetuned_version: str = "scorer-lora@v1"
    hosted_url: str = "https://api.groq.com/openai/v1"
    hosted_model: str = "openai/gpt-oss-20b"
    llm_api_key: SecretStr | None = None
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2
    usd_per_mtok_in: float = 0.0
    usd_per_mtok_out: float = 0.0
