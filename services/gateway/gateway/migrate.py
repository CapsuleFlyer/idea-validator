"""Run the Alembic migrations (called at start-up when DATABASE_URL points at Postgres)."""

from __future__ import annotations

from pathlib import Path


def upgrade(url: str) -> None:
    from alembic import command
    from alembic.config import Config

    here = Path(__file__).resolve().parent.parent       # services/gateway/ (or /app in the image)
    cfg = Config(str(here / "alembic.ini"))
    cfg.set_main_option("script_location", str(here / "alembic"))
    cfg.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(cfg, "head")
