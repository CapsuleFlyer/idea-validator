# Status of every module (rows for M1, M2, M8 and M13 updated after the initial commit; the rest are as of the initial commit)

**Real** = implemented and tested. **Thin** = works end to end but simple. **Stub** = placeholder. **TODO** = not started.

| Module | State | What exists | What is missing (do next) |
|---|---|---|---|
| M11 Verdict Engine | **Real** | 4 gates, weights per goal, thresholds, floor, confidence, sensitivity (14 runs), what-if, ConfigMap config. 36 tests incl. the worked example | Tune weights/thresholds on your labelled set (Guide 10) and justify changes in an ADR |
| M10 Scoring Model | **Thin** | Rubric loader, prompt format shared with training data, stub / hosted / fine-tuned chain, retry once, fallback, abstain, evidence-id check | The fine-tuned model itself (data, LoRA, serving). `heuristic_score` is a stand-in |
| M10t Fine-tuning | **Thin (never run on real data/GPU)** | `draft_labels.py`, `check_labels.py`, `build_dataset.py` (prompt text taken from the scorer, split by idea, excludes labelled set), `train_lora.py` + Colab notebook, `compare_models.py`, `k8s/base/model-server.yaml` (0 replicas until the GGUF is loaded). Tested offline on synthetic cards only | Real cards, >=300 examples, >=60 hand-checked, run on Colab, comparison table (`docs/finetune-settings.md`) |
| M12 Critic | **Thin** | Lexical claim check, challenge, input rail, approval gate | LLM-assisted check behind the same interface; wire approval (U4) through gateway/UI |
| M5 Tool Layer | **Real** | allow-list, https only, no IPs, robots.txt, rate limit, cache, back-off, size limit, sanitiser. 15 tests | Add connectors beyond HN; NetworkPolicy test on a real cluster |
| M4 Scouts | **Thin** | Hacker News, GitHub and dev.to scouts via M5 (parsers tested on recorded fixtures, never on the live sites); CronJobs; `scripts/collect_cards.sh`, `scripts/card_report.py` | Run them: >=1,500 real cards from >=3 sources. Reddit / Product Hunt are optional (need keys) |
| M6 / M6i KB | **Thin** | JSONL snapshot, dedupe, chunks keep card ids, BM25 + Chroma vectors + RRF, filters, stats, 27 SYNTHETIC seed cards | Real data, Postgres `cards` tables, tuned rerank, **retrieval quality on 20 hand-written queries**, freshness/coverage report |
| M7 Niche Analyst | **Thin** | niches, monthly series, trend slope, rising/flat/saturated/emerging, gaps with card ids | Real clustering (embeddings) instead of tags |
| M8 Idea Generator | **Thin** | rule-based ideator and skeptic, plus an LLM ideator and skeptic (`IDEATION_PROVIDER=hosted`, any OpenAI-compatible endpoint) that falls back to the rules on any failure. Ideas take their evidence ids from the gap, never from the model. Discover runs a debate loop of up to 3 rounds and drops an idea when the critic accepts 2 or more evidence-backed objections (`drop_at`). Tested with recorded model replies and a fake OpenAI-compatible server; **not yet run against a live provider** | Run it with a real key; tune `drop_at`; the skeptic's objection kinds only lower the three scores in `OBJECTION_TARGET` |
| M9 Validation agents | **Thin** | 4 scorers -> 6 dimensions, computed features, gate inputs (effort, risk, duplicate) | Better features (effort estimate is crude), LLM-assisted judgment |
| M3 Orchestrator | **Thin** | Validate + Discover state machines, parallel scorers, budget, tracing, SSE events, record/replay clients, what-if reuse | Retries/timeouts per step, clarifying questions (U5), approval pause (U4), re-run only what changed on profile edit |
| M13 AgenticOps | **Thin** | trace store + API, summary, dashboard numbers, drift report function, replay CLI, Prometheus metrics, eval harness, behaviour tests (invalid scorer JSON, tool timeout, empty source, poisoned page, record-then-replay: `services/orchestrator/tests/test_behaviour.py`) | Grafana/page dashboard, drift report job after ingestion |
| M1 Gateway + UI | **Thin** | auth, profile, validate/discover, SSE, what-if, challenge, history/versions/compare endpoints, rate limit. One-page UI with Discover (ranked and dropped ideas), verdict card, Challenge per score, what-if, History and Compare, with jsdom component tests (`cd services/ui && npm install && npm test`) | Approvals (U4) and clarifying questions (U5) need the orchestrator to pause a run; **React UI**; run the UI tests in CI |
| M2 Profile/Session/Cache | **Thin** | Postgres repositories + Alembic migration, Redis verdict cache with version-aware keys, layered routes/services/repositories (see `services/gateway`) | Run against real Postgres and Redis in the cluster; cache-hit visibility on the UI |
| M14 Platform | **Untested** | Dockerfiles x11, compose, kustomize, NetworkPolicy, probes, limits, HPA, CronJob, eval Job, PR workflow, Jenkinsfile, scripts | Build images, run on kind+Calico, measure requests/limits with `kubectl top`, Jenkins container, branch protection, screenshots |

## Known shortcuts to be honest about in the report
- Seed cards are **synthetic** (`.invalid` URLs). Delete them once the scouts have real data.
- Rubric worked examples (one per level) are illustrative, written by us, not taken from real cards.
- `eval/labelled_ideas.jsonl` has 3 **placeholder** labels; `eval/baseline.json` is a placeholder. `eval/candidates.jsonl` holds 36 ideas to label (`eval/label_tool.py`).
- Most services' tests could not be run in the environment where the latest additions were written (no FastAPI/Postgres/Docker/GPU): run `make test` first.
- The description names four scorers and six dimensions: giving Learning to the Feasibility scorer is **our assumption** (`SCORER_GROUPS`).
- Resource requests/limits in `k8s/` are **placeholders**, not measurements.
