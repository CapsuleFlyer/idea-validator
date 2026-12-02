# Idea Generator with Go / No-Go (CS4032 semester project)

Multi-agent system that helps a student pick a project. **Discover** proposes ideas that fit a profile;
**Validate** returns GO / PIVOT / NO-GO / INSUFFICIENT_EVIDENCE with evidence, what would change it, and how stable it is.
**The verdict comes from plain code (`services/verdict`), never from a model.**

This is the **initial commit**: a thin but *working* vertical slice of almost every module, with tests, so you can
improve each part instead of starting from nothing. Read `docs/STATUS.md` first: it lists what is real, what is a stub, and what is TODO.

## Run the tests (no Docker, no network, no model)

```bash
make venv
make test          # 134 tests, including the spec's worked example (70.5 -> 69.9 -> 73.5) and a full end-to-end Validate/Discover run
```

## Run it locally

```bash
cp .env.example .env
make up            # docker compose; UI at http://localhost:8080
```
Register, save a profile, validate an idea (try the pre-filled one, then an idea in the `pottery` niche to see INSUFFICIENT_EVIDENCE).
It starts with `SCORER_PROVIDER=stub` (deterministic, free). Set `hosted` + `LLM_API_KEY` (Groq) to use a real model.

## Run it on Kubernetes (the deployment target)

```bash
make kind-up && kubectl apply -f https://raw.githubusercontent.com/projectcalico/calico/v3.28.0/manifests/calico.yaml  # NetworkPolicy needs Calico
make images   # then: for s in gateway orchestrator kb agents scorer verdict critic toolgate agentops scouts ui eval; do kind load docker-image idea-validator/$s:$(git rev-parse --short HEAD); done
kubectl apply -f k8s/base/namespace.yaml && kubectl -n idea-validator create secret generic idv-secrets --from-literal=JWT_SECRET=$(openssl rand -hex 24) --from-literal=LLM_API_KEY=
make deploy && make status
```
More in `docs/RUNBOOK.md`. **The Docker images and Kubernetes manifests have not been built or applied yet** (they were written and schema-validated with kubeconform, but this scaffold was produced without a Docker daemon or a cluster). Your first job is to build them and fix what breaks.

## Layout

| Path | What |
|---|---|
| `libs/common` | shared schemas (Guide section 2), JSON logging, tracing, guardrails/sanitiser, LLM client, app kit |
| `services/gateway` | M1 (+M2 in memory): auth, profile, runs, SSE passthrough, what-if |
| `services/orchestrator` | M3: Validate + Discover workflows, budgets, tracing, record/replay |
| `services/kb` | M6: hybrid search (BM25 + vector via Chroma/Ollama, RRF), filters, card ids, dedupe, snapshot |
| `services/agents` | M7 analyst, M8 ideator/skeptic, M9 four scorers + computed features |
| `services/scorer` + `rubrics/` | M10: rubric-driven scoring, stub / hosted / fine-tuned chain with retry + fallback + abstain |
| `services/verdict` + `config/verdict.json` | M11: gates, weights, thresholds, sensitivity, what-if (the ConfigMap source) |
| `services/critic` | M12: claim check, challenge, input rail, approval gate |
| `services/toolgate` | M5: the only internet exit (allow-list, robots.txt, rate limit, cache, sanitiser) |
| `services/scouts` | M4: Hacker News scout (cron + on demand) |
| `services/agentops` | M13: trace store, run summaries, dashboard numbers, drift report, replay |
| `services/ui` | M1 web page (one static page for now) |
| `jobs/evaluation`, `jobs/finetune`, `eval/` | eval harness + confusion matrix; fine-tuning data builder; labelled set (placeholder) |
| `k8s/` | kustomize base + dev overlay, NetworkPolicy (only toolgate reaches the internet), probes, limits, HPA, CronJob, eval Job |
| `.github/workflows`, `Jenkinsfile`, `scripts/` | PR checks; delivery + nightly eval |
| `reference/` | code copied from your RAHBAR and CivicPulse repos to port (see `reference/README.md`) |
| `docs/` | STATUS, RUNBOOK, decision records, AI-usage log, contribution table |

## Rules that are easy to break (from the spec)
Protected `main`, PRs only, one review from the other member; conventional commits; one deliberate merge conflict (keep the screenshot);
no secrets in git; never train on `eval/labelled_ideas.jsonl`; fetched text is data, never instructions.
