# 0004 How the verdict rules are tuned (and kept from overfitting)
Status: Proposed (TODO(team): change to Accepted and fill in the numbers after you run it)
Context: ADR 0001 puts the verdict in deterministic code. The thresholds (T_go, T_no), the floor and the per-goal weights are our
first guesses; we have a labelled set of independent human verdicts to check them against.
Options: (1) keep the first guesses, (2) tune by hand until the numbers look good, (3) a fixed, repeatable search that ranks candidates
by false GOs first, then agreement, then distance from the current rules, and is cross-validated.
Decision: (3), implemented in `jobs/evaluation/tune_verdict.py`. Scores from one real run are captured once (`run_eval.py --capture`),
then replayed through the real engine, so tuning needs no model calls and is repeatable.
Why: a GO on an idea the humans call NO-GO costs the student a semester, a missed GO costs little, so false GOs are ranked first.
Preferring the smallest change from the current rules and limiting weight moves to +/-10 points stops us fitting noise. K-fold
cross-validation (`--cv 5`) shows how the procedure does on ideas it did not see; with a small set a large gap between in-sample and
held-out agreement means the rules are too tightly fitted.
Results: TODO(team): before/after confusion matrices, kappa between labellers, the cross-validated figures, and which thresholds moved.
Cost: with ~36 ideas the result is noisy; a single idea changes agreement by ~3 points. INSUFFICIENT_EVIDENCE comes from gates and
confidence, so tuning cannot fix a model that scores badly.
AI use: Drafted by AI; TODO(team): record what you changed and your own justification of each moved threshold.
