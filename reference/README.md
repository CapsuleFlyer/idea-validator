# reference/: code copied from your two earlier projects

NOT part of the build (it is excluded from Docker images and CI). It is here so you can port
working, already-debugged code instead of starting from nothing. When you port something, move
it into `services/` or `libs/`, adapt it, add tests, and delete the reference copy.

| Need (module) | Port from | Notes |
|---|---|---|
| Postgres, Alembic migrations, layered routes/services/repositories (M2) | `civicpulse/backend-app/` (`db.py`, `models.py`, `repositories/`, `services/`), `civicpulse/alembic/` | Replace the in-memory dicts in `services/gateway/gateway/main.py`. Tables are in Guide figure 1. |
| Redis cache and rate limiter (M2, M1) | `civicpulse/backend-app/providers/cache.py`, `middleware.py` | Cache key MUST include profile and rubric versions (Guide section 12). |
| React UI with tests (M1 'component tests') | `civicpulse/frontend-src/`, `civicpulse/package.json` | The current UI is one static page so the slice runs; replace it with this and write Vitest component tests. |
| Chroma store, Ollama embeddings, chunker (M6/M6i) | `rahbar/api-app/retrieval/chroma.py`, `rahbar/indexer/` | `services/kb` already has the hybrid index and a Chroma adapter; port the batch indexer and the ingest CLI. |
| Retrieval quality measurement (M6: 20 hand-written queries) | `rahbar/eval/` | recall@k / MRR harness; wire it into the CI retrieval gate. |
| Kubernetes: Chroma/Redis StatefulSets, Jobs, kustomize overlays | `rahbar/k8s/` | Add Postgres/Redis/Chroma StatefulSets to `k8s/base/`. |
| CI/CD workflows, Makefile habits | `rahbar/github-workflows/`, `rahbar/Makefile`, `civicpulse/docs/` | `civicpulse/docs/` has ADR and AI-usage examples. |
