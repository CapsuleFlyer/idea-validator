# Plan to finish (what is left, in the order that avoids waiting)

Legend: **[you]** needs your machine / accounts / judgment. **[done]** exists in the repo but has only been run on synthetic or
fixture data. Nothing below has been run on a real cluster, a real GPU, or real scraped data yet.

## Week-one rule: everything goes through pull requests
The contribution table must match the git history, and the report needs screenshots of protected `main`, a PR with required
checks, a green and a red run, and a merge-conflict PR. So: push this repo, protect `main` (require the `test` and `docker`
checks, require 1 review), and from now on **each of you commits your own work through PRs the other reviews**.

## Critical path (data feeds everything else)
1. **[you] Run the test suite on your machine** (`make venv && make test`). Most services could not be tested where this work was
   done (no FastAPI/Postgres/Docker there). Fix whatever fails before building on it. Also run `ruff check libs services jobs scripts eval`.
2. **[you] Bring the cluster up** (`docs/RUNBOOK.md`): kind + Calico, `make images`, create the secret, `make deploy`, `make smoke`.
   Do this early: it is the part most likely to hide surprises, and it is "written, never run".
3. **[you] Collect real cards** while you do the rest: put `CONTACT_EMAIL` in `.env`, then `scripts/collect_cards.sh run`.
   Sources: Hacker News, GitHub, dev.to (3 platforms). Re-run on another day for more, then `scripts/collect_cards.sh report`.
   Target: >= 1,500 cards, >= 3 sources with 50+ each. Commit `services/kb/data/cards_snapshot.jsonl` and set `SEED_FILE` to it in
   the KB config so the cluster loads real data. Delete the synthetic seed from the KB once this works.
4. **[you] Retrieval numbers** (needs cards): hand-write >= 20 queries in `eval/retrieval/queries.jsonl`
   (format in `queries.template.jsonl`), run `eval/retrieval/run_retrieval_eval.py` for keyword-only and for the live hybrid KB
   (`docker-compose.collect.yml --profile hybrid`), then update ADR 0003 with the real numbers and write
   `eval/retrieval_baseline.json` (`--write-baseline`) so the CI gate turns on.
5. **[you, both] Labelled set** (does not need real cards, start today): `python eval/label_tool.py init --who <name>`,
   each of you labels all 36 candidates alone, then `merge`. Report kappa and the number of disagreements.
6. **[you] Evaluate and tune**: run the system on the labelled ideas with `--capture`, then
   `python jobs/evaluation/tune_verdict.py --cv 5` (add `--weights` if you have >= 5 ideas per goal). Write ADR 0004 from the real
   before/after matrices. Save the baseline with `run_eval.py --write-baseline`.
7. **[you] Fine-tune** (needs cards): follow `docs/finetune-settings.md`. About 1 evening of hand-checking (>= 60 rows) and one
   Colab session. Then `compare_models.py`.

## Code still missing (spec "must have" items not yet implemented)
Each is a separate PR. Reference implementations to port are in `reference/civicpulse` and `reference/rahbar`.
| Item | Spec | Size |
|---|---|---|
| Postgres + Alembic + routes/services/repositories layering; Redis cache and rate limiter, cache key includes profile + rubric versions | M2 | largest |
| Gateway: approve (U4), clarifying-question answer (U5), challenge (U8), versions/compare (U9) | M1, U4-U9 | medium |
| UI: profile, Discover, verdict card with gates/sensitivity, what-if, challenge, history. Component tests | M1 | medium |
| Orchestrator: per-step retries/timeouts, approval pause, clarifying questions, re-run only what changed on profile edit | M3 | medium |
| Debate loop up to 3 rounds, drop defeated ideas | M8 | small |
| Behaviour tests: scorer returns invalid JSON, tool timeout, empty source, poisoned page | M13 | small |
| Dashboard (Grafana or a page) + drift report job after each ingestion run | M13 | small |
| Jenkins run: container, pipeline, nightly eval, one green and one failing run | M14 | medium |
Cheap wins: the Learning dimension is scored inside the Feasibility scorer (`SCORER_GROUPS`): say so in the report as an assumption.

## Open design problem to decide (see ADR 0005)
`k8s/base/networkpolicy.yaml` lets only the tool layer reach the internet, but the scorer's **hosted fallback calls Groq directly**,
so it will be blocked in-cluster. Pick one of the options in ADR 0005 before you demo the fallback.

## Last
Screenshots (`docs/SCREENSHOTS.md`), report (`docs/REPORT-OUTLINE.md`, <= 10 pages), AI-usage log, contribution table, demo run-through.
