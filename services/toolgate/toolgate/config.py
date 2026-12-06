from __future__ import annotations

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=None, extra="ignore", case_sensitive=False)

    log_level: str = "INFO"
    # Official APIs first (Guide section 5). Anything not listed here is refused.
    allow_domains: str = "hacker-news.firebaseio.com,api.github.com,dev.to,oauth.reddit.com,api.producthunt.com"
    # Official JSON APIs publish no robots.txt for API use; every OTHER allowed domain is checked.
    robots_exempt: str = "hacker-news.firebaseio.com,api.github.com,dev.to,oauth.reddit.com,api.producthunt.com"
    user_agent: str = "IdeaValidatorBot/0.1 (university course project; contact: set-in-configmap)"
    min_interval_seconds: float = 1.0       # per-domain rate limit
    max_wait_seconds: float = 5.0           # longer than this and we refuse rather than sleep
    cache_ttl_seconds: int = 3600
    timeout_seconds: float = 10.0
    max_bytes: int = 1_000_000
    max_retries: int = 2
