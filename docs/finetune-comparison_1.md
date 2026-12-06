# Model comparison on the hand-checked test rows (n = 36)

Test rows come from ideas never used in training. Gold = the human-checked score. The hosted model wrote the draft labels, and the reviewer changed **0 of 36** rows, so the hosted row measures agreement with its own drafts, not independent accuracy.

The fine-tuned row below is a fresh run of the exported GGUF (Q4_K_M) served locally with llama.cpp (`ghcr.io/ggml-org/llama.cpp:server`, `-c 2048`, CPU only, in Docker on WSL), using `validate_gguf.py`: temperature 0, JSON mode, `max_tokens` 300, the same system and user text as in training (no rubric anchors). Raw replies are in `gguf_validation.json`. The base and hosted rows come from the earlier evaluation (`jobs/finetune/data/base_eval.json`), run on different hardware, so latency is not comparable across rows.

| Model | MAE | Within 1 point | Valid JSON | Invented evidence ids | Sec / score | Cost / score |
|---|---|---|---|---|---|---|
| Always predict the mean score (reference) | 1.29 | not computed | n/a | n/a | n/a | n/a |
| Base Llama-3.2-1B-Instruct (earlier run) | none (0 valid rows) | 0% | 0% (26 invalid JSON, 10 out of range) | n/a | 1.18 | free |
| Fine-tuned (LoRA, Q4_K_M), local GGUF run | **0.81** | **78%** (28/36) | **100%** | 0 (3 of 3 cited ids are real) | 5.4 (CPU, Docker) | free (own hardware) |
| Fine-tuned, earlier evaluation | 0.92 | 69% (25/36) | 100% | 0 | 0.49 | free |
| Hosted (drafted the labels) | 0.0 (circular) | 100% (circular) | not measured | not measured | not measured | not measured |

The two fine-tuned runs differ by 0.11 MAE (3 more rows land within 1 point: 28 vs 25 of 36). They use the same weights but different serving setups, so treat the gap as run-to-run variation on a small test set, not an improvement.

## Evidence citation
- No fine-tuned output cited an id that does not exist: all 3 ids cited in the local run are real.
- But the model cites at least one id in only 2 of 36 outputs (34 of 36 have an empty `evidence_ids`), while the gold labels cite ids in 15 of 36. It abstains from citing too often, and a scorer that cites nothing counts as an abstention in the live system. This is the main weakness to fix next (more training rows with ids, or a penalty for empty ids when evidence exists). "Invented ids: 0" is true but rests on only 3 cited ids.

## Error profile (fine-tuned, local GGUF run)
Total absolute error is 29 points over 36 rows (MAE 0.81). 8 of 36 rows are off by more than 1 point.

| Dimension | MAE (6 rows each) |
|---|---|
| Demand and pain | 0.33 |
| Differentiation | 0.33 |
| Risk | 0.33 |
| Competition | 1.17 |
| Feasibility | 1.17 |
| Learning | 1.50 |

With 6 rows per dimension, one miss of 3 points moves a dimension's MAE by 0.5, so these per-dimension numbers are only indicative.

## Where fine-tuning did not help
In the earlier evaluation, three outputs were off by 3 (gold 1, predicted 4): one feasibility row (`gh_1432128329`) and two learning rows (`gh_101289638`, `gh_1188665549`). In the feasibility case the model wrote that the project "fits 5 hrs/week" and the skill "is likely learnable", although the student has only 40 hours and lacks the skill. It reads the profile loosely and defaults to a middle-high score. Feasibility feeds a hard gate in the verdict engine, so this error type matters most. The base model and the stub fail differently, but the fix is likely more training examples with low feasibility scores, not more epochs. The local run is again weakest on feasibility, competition and learning, which is consistent with this.

## Caveats
n = 36 with one reviewer; a second reviewer and 24 more checked rows are needed to reach the required 60. Gold labels equal the hosted model's drafts, so MAE measures agreement with those drafts. Numbers will move on a larger test set. Latency depends on hardware: 5.4 s here is CPU in Docker and is not comparable with the earlier 0.49 s.
