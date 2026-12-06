# Model comparison on the hand-checked test rows (n = 36)

Test rows come from ideas never used in training. Gold = the human-checked score. The hosted model wrote the draft labels, and the reviewer changed **0 of 36** rows, so the hosted row measures agreement with its own drafts, not independent accuracy.

| Model | MAE | Within 1 point | Valid JSON | Invented evidence ids | Sec / score | Cost / score |
|---|---|---|---|---|---|---|
| Base Llama-3.2-1B-Instruct | none (0 valid rows) | 0% | 0% (26 invalid JSON, 10 out of range) | n/a | 1.18 | free |
| Fine-tuned (LoRA, Q4_K_M) | **0.92** | **69%** (25/36) | **100%** | 0 | **0.49** | free (own hardware) |
| Hosted (drafted the labels) | 0.0 (circular) | 100% (circular) | not measured | not measured | not measured | not measured |

## Evidence citation
- No fine-tuned output cited an id that does not exist.
- But the fine-tuned model cites at least one id in 8 of 36 outputs, while the gold labels do in 15 of 36. It abstains from citing too often, and a scorer that cites nothing counts as an abstention in the live system. This is the main weakness to fix next (more training rows with ids, or a penalty for empty ids when evidence exists).

## Error profile (fine-tuned)
Exact 17, off by 1: 8, off by 2: 8, off by 3: 3.

| Dimension | MAE | Within 1 |
|---|---|---|
| Differentiation | 0.33 | 6/6 |
| Risk | 0.33 | 6/6 |
| Demand and pain | 0.83 | 4/6 |
| Competition | 1.17 | 3/6 |
| Feasibility | 1.17 | 3/6 |
| Learning | 1.67 | 3/6 |

## Where fine-tuning did not help
Three outputs were off by 3 (gold 1, predicted 4): one feasibility row (`gh_1432128329`) and two learning rows (`gh_101289638`, `gh_1188665549`). In the feasibility case the model wrote that the project "fits 5 hrs/week" and the skill "is likely learnable", although the student has only 40 hours and lacks the skill. It reads the profile loosely and defaults to a middle-high score. Feasibility feeds a hard gate in the verdict engine, so this error type matters most. The base model and the stub fail differently, but the fix is likely more training examples with low feasibility scores, not more epochs.

## Caveats
n = 36 with one reviewer; a second reviewer and 24 more checked rows are needed to reach the required 60. Numbers will move on a larger test set.
