# Fine-tuning: settings and results (M10 / M10t)

Trained with Unsloth on a free Colab T4 (not `train_lora.py`; the notebook used Unsloth's trainer). Every value below was read from `trainer_state.json`, `adapter_config.json` and `training_args.bin` of the run. Raw files: `docs/finetune/`.

| Setting | Value |
|---|---|
| Base model | Llama-3.2-1B-Instruct (`unsloth/Llama-3.2-1B-Instruct-unsloth-bnb-4bit`) |
| Method | QLoRA: 4-bit base, LoRA adapters (peft 0.22.0) |
| LoRA rank / alpha / dropout | 16 / 32 / 0.05 |
| LoRA target modules | q, k, v, o, gate, up, down projections |
| Learning rate / schedule | 2e-4, linear, 10 warmup steps |
| Epochs | 5 (135 steps, 27 per epoch) |
| Batch size | 2 per device; 27 steps per epoch on 216 rows implies an effective batch of 8 (check the notebook's gradient-accumulation setting, `training_args.bin` printed 1) |
| Optimizer / weight decay | AdamW 8-bit / 0.001 |
| Precision | fp16 |
| Seed | 3407 |
| Train / val / test rows | 216 / 24 / 36 (split by idea; labelled set excluded) |
| GPU | Tesla T4, 15 GB |
| Training time | 30 mins |
| Final export | merged, quantised to GGUF Q4_K_M (808 MB), served CPU-side |
| Model file | GitHub release: https://github.com/CapsuleFlyer/idea-validator/releases/tag/v1.0-scorer-lora (weights are not in git) |

## Loss curve

| Epoch | Train loss (last logged) | Validation loss |
|---|---|---|
| 1 | 0.896 | 0.729 |
| 2 | 0.531 | **0.560** |
| 3 | 0.426 | 0.550 |
| 4 | 0.256 | 0.593 |
| 5 | 0.184 | not logged |

Training loss keeps falling while validation loss bottoms out around epoch 2 to 3 and rises at epoch 4. That is mild overfitting on 216 rows. The final checkpoint (epoch 5) was used, with no best-checkpoint selection (`best_metric` is None). A rerun with 3 epochs, or `load_best_model_at_end`, is the obvious next step.

## Local validation of the exported GGUF
The exported `Llama-3.2-1B-Instruct.Q4_K_M.gguf` was served locally and scored on the 36 held-out test rows with `validate_gguf.py`. Full table and discussion: `docs/finetune-comparison.md`.

| Item | Value |
|---|---|
| Server | llama.cpp (`ghcr.io/ggml-org/llama.cpp:server`), `-c 2048`, alias `scorer-lora`, CPU only, Docker on WSL |
| Request | `/v1/chat/completions`, temperature 0, JSON mode, `max_tokens` 300, no rubric anchors in the prompt |
| Valid JSON | 36 / 36 (100%) |
| MAE vs gold | 0.81 (always predicting the mean: 1.29) |
| Within 1 point | 78% (28 / 36) |
| Evidence ids | 3 cited in total, all real; 34 of 36 replies cite none (gold cites in 15 of 36) |
| Latency | 5.4 s per score on CPU in Docker |

The earlier evaluation of the same model (MAE 0.92, within 1 point 69%, 0.49 s per score) used a different setup, so the two runs are not directly comparable on latency, and their accuracy difference is within what a 36-row test set can move.

## Known limits of this run
- Fewer than the required 300 examples (276 in total) and 36 hand-checked rows, all by one reviewer. See `docs/finetune-comparison.md`.
- The test set is only 36 rows (6 per dimension), so all numbers are noisy.
- The model rarely cites evidence ids (2 of 36 replies), so in the live system most of its scores would count as abstentions.
- Not deployed to the cluster at the time of writing (`model-server` at 0 replicas, `SCORER_PROVIDER: stub`).
