# What was measured and what was simulated (evaluation, M10/M11)

Read this before any number from the evaluation is quoted. Only the first table is a measurement.

## 1. Measured (real system, real labels)
Scorer: the deterministic `stub` provider running in the Kubernetes cluster. Labels: 36 ideas labelled by one person
(`eval/labelled_ideas.jsonl`; single labeller, so no inter-annotator kappa). Command: `jobs/evaluation/run_eval.py`.

| | Value |
|---|---|
| Agreement with the human verdicts | 22 / 36 = 61.1% |
| False GO (system GO, human NO-GO) | 6 |
| Missed GO (system not GO, human GO) | 0 |

Tuning attempted on these real stub scores (`tune_verdict.py --cv 5`; confusion matrices in the tuning log):
the best rule set by our ranking (fewest false GOs first) moved `T_go` to 80, giving 3 false GOs but 8 missed GOs and 47.2%
agreement (5-fold held-out: 61.1% -> 47.2%). **Decision: the change was not applied.** With scores that do not separate GO from
NO-GO, thresholds cannot fix the errors; they only trade one error for another (see ADR 0004).

## 2. Attempted with a hosted model, blocked by a rate limit (measured failure, not a result)
`SCORER_PROVIDER=hosted` (Groq, `openai/gpt-oss-20b`, free tier). Findings from the runs and logs:
- First runs: the model cited card ids instead of chunk ids, so the scorer abstained (a real bug, fixed: card ids now map to
  the chunk in the same evidence list).
- Later runs: 179 of 216 dimension scores abstained with `HTTP 429`. Groq's message: tokens per day (TPD) limit 200,000, used
  198,891. The free daily allowance was spent by repeated evaluation runs. The scorer correctly refused to wait ~19 minutes and
  abstained instead of guessing, which the verdict engine turns into INSUFFICIENT_EVIDENCE.
- **No hosted-model agreement or false-GO figure is reported**, because no complete hosted run exists.
- A paid provider was not used.

## 3. SIMULATED (pipeline demonstration only, NOT a measurement of any model)
`jobs/evaluation/simulate_scores.py` takes the real stub scores from section 1, adds seeded Gaussian noise (sigma 0.6 on the
0-5 scale, seed 7), and writes files whose names contain `SIMULATED` and whose rows carry `"simulated": true`. The real verdict
engine and the real tuner then run on them. Result on that file: untuned agreement 52.8% (5 false GOs); the tuned rules gave
47.2% in-sample and 44.4% held-out. These figures exist to show the evaluation and tuning pipeline working end to end. They say
nothing about how good a real model would be. Every screenshot, table or sentence that uses them must say SIMULATED.

## 4. Real defects found and fixed while doing this (these are findings)
- Scorer rejected valid citations of a card id (fixed; test added).
- Critic `/challenge` answered HTTP 400 to every request: its body model was defined inside `create_app()` while the module uses
  `from __future__ import annotations` (fixed; regression test added).
- Service-to-service timeouts were shorter than the scorer's retry window (made configurable).
- Label drafting crashed on a real card whose name was 2 characters and tried to build ~53,000 requests from 8,887 cards (fixed).
