"""In-process wiring of the real kb/agents/scorer/verdict/critic apps (no network)."""
from __future__ import annotations

from pathlib import Path

from agents.main import create_app as agents_app
from agents.validators import HttpScorerClient
from critic.main import create_app as critic_app
from httpx import ASGITransport
from kb.config import Settings as KbSettings
from kb.main import create_app as kb_app
from orchestrator.clients import Services
from scorer.config import Settings as ScorerSettings
from scorer.main import create_app as scorer_app
from verdict.main import create_app as verdict_app

ROOT = Path(__file__).parents[3]


def wired_services(tmp_path) -> Services:
    kb = kb_app(KbSettings(data_dir=str(tmp_path), seed_file=str(ROOT / "services/kb/data/seed_cards.jsonl")))
    scorer = scorer_app(ScorerSettings(rubrics_dir=str(ROOT / "rubrics")))
    scorer_client = HttpScorerClient("http://scorer", transport=ASGITransport(app=scorer))
    agents = agents_app(scorer=scorer_client, kb_url="http://kb", kb_transport=ASGITransport(app=kb))
    return Services(
        {"kb": "http://kb", "agents": "http://agents", "verdict": "http://verdict", "critic": "http://critic"},
        transports={"kb": ASGITransport(app=kb), "agents": ASGITransport(app=agents),
                    "verdict": ASGITransport(app=verdict_app()), "critic": ASGITransport(app=critic_app())})
