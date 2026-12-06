# Screenshot checklist (spec section 6.3). One-line caption each. Save into `docs/screenshots/NN-name.png`.

| # | Screenshot | How to produce it |
|---|---|---|
| 1 | Protected `main` | GitHub > Settings > Branches: rule requiring PR, 1 review, checks `test` and `docker` |
| 2 | PR with required checks | any PR showing the checks and the "review required" state |
| 3 | Merge-conflict PR | two branches edit the same line (e.g. `config/verdict.json`), open both PRs, merge one, resolve the conflict on the other, screenshot the conflict and the resolution |
| 4 | Green and failing GitHub Actions | failing: push a PR that breaks a test or lowers recall@5 / agreement below baseline; green: the fix |
| 5 | Green and failing Jenkins run | failing: make the nightly eval gate fail (`scripts/check_eval.sh` with a worse config); green: the fix |
| 6 | All pods running | `make status` (or `kubectl get pods -n idea-validator`) |
| 7 | Rollout and rollback | `kubectl set image deploy/gateway gateway=idea-validator/gateway:BAD`, `kubectl rollout status` (fails), `make undo`, `rollout status` (ok) |
| 8 | NetworkPolicy test | from a non-toolgate pod the `urlopen('https://example.com')` call fails; from the toolgate pod it works (commands in RUNBOOK) |
| 9 | UI: profile, Discover results, verdict card, challenge, what-if (version 2), INSUFFICIENT EVIDENCE | run each flow; for INSUFFICIENT use an obscure niche idea (GlazeBook) |
| 10 | A trace | `GET /traces/<run_id>` or `python -m agentops.replay <run_id>` |
| 11 | Dashboard and a drift report | dashboard numbers from agentops; drift report after an ingestion run |
| 12 | Retrieval result | output of `eval/retrieval/run_retrieval_eval.py` (keyword vs hybrid) |
| 13 | Fine-tuning comparison | `docs/finetune-comparison.md` table |
Also keep: before/after confusion matrices (`jobs/evaluation/tune_verdict.py` output) and `docs/data-report.md` for the report.
