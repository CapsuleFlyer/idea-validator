"""Alembic environment: the database URL is read from DATABASE_URL (a Kubernetes Secret), never stored in git."""

import os

from alembic import context
from gateway.models import Base
from sqlalchemy import create_engine, text

config = context.config
target_metadata = Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or os.environ["DATABASE_URL"]


def run_migrations_online() -> None:
    engine = create_engine(_url())
    with engine.connect() as conn:
        postgres = conn.dialect.name == "postgresql"
        if postgres:        # two gateway replicas start together: only one may migrate at a time
            conn.execute(text("SELECT pg_advisory_lock(727274)"))
            conn.commit()
        try:
            context.configure(connection=conn, target_metadata=target_metadata)
            with context.begin_transaction():
                context.run_migrations()
            conn.commit()
        finally:
            if postgres:
                conn.execute(text("SELECT pg_advisory_unlock(727274)"))
                conn.commit()


run_migrations_online()
