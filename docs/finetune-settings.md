# Fine-tuning: how to run it and what to record (M10 / M10t)

Everything below is a **procedure**. No training has been run yet: the settings table and the results are empty on purpose.
Fill them from `run_settings.json` and `docs/finetune-comparison.md` after you run it. Do not write numbers you did not measure.

## 1. Data (needs real cards first: `scripts/collect_cards.sh run`)
```bash
# draft >= 300 examples with a hosted teacher model (free Groq key), 10 first to check the format and the quota
LLM_API_KEY=... python jobs/finetune/draft_labels.py --cards services/kb/data/cards_snapshot.jsonl --limit 10 --out /tmp/try.jsonl
LLM_API_KEY=... python jobs/finetune/draft_labels.py --cards services/kb/data/cards_snapshot.jsonl --per-dimension 70 --out jobs/finetune/out/examples.jsonl
python jobs/finetune/draft_labels.py --report jobs/finetune/out/examples.jsonl      # examples per dimension x score level
python jobs/finetune/check_labels.py --examples jobs/finetune/out/examples.jsonl --who <you> --n 70   # BOTH members: >= 60 checked in total
python jobs/finetune/build_dataset.py --examples jobs/finetune/out/examples.jsonl --out jobs/finetune/out
```
`--offline` makes labels from the scorer's own heuristic. It exists to test the pipeline. **Never submit a model trained on offline labels.**
`build_dataset.py` excludes every idea in `eval/labelled_ideas.jsonl` (by id and by title) and splits by idea into train / val / test.
Commit `jobs/finetune/out/*.jsonl` (the spec wants the data in the repository); they are small.

## 2. Train (Colab or Kaggle, free T4)
Open `jobs/finetune/train_colab.ipynb`, or run `train_lora.py` directly (the command is at the top of the file). It writes
`run_settings.json` and `training_log.json`: copy both into `docs/finetune/` and paste the settings below.

| Setting | Value |
|---|---|
| Base model | _(default Qwen/Qwen2.5-1.5B-Instruct; fill in what you used)_ |
| LoRA rank / alpha / dropout | _from run_settings.json_ |
| Learning rate / epochs / batch size (x grad accum) | _from run_settings.json_ |
| QLoRA (4-bit) | _yes / no_ |
| Train / val / test rows | _from build_dataset.py output_ |
| Training time and GPU | _from run_settings.json_ |
| Final validation loss | _from run_settings.json, and the curve from training_log.json_ |

## 3. Quantise and publish (do not commit weights)
Commands are at the bottom of `train_lora.py` (llama.cpp `convert_hf_to_gguf.py`, then `llama-quantize ... Q4_K_M`). Attach the
`.gguf` to a **GitHub release** and put the link here: _TODO_.

## 4. Load the model into the cluster and serve it
The model-server pod cannot download anything (NetworkPolicy: only the tool layer reaches the internet), so copy the file in:
```bash
kubectl apply -k k8s/overlays/dev                       # creates the model-store PVC; model-server starts at 0 replicas
kubectl -n idea-validator run loader --image=busybox:1.36 --restart=Never --overrides='{"spec":{"containers":[{"name":"loader","image":"busybox:1.36","command":["sleep","3600"],"volumeMounts":[{"name":"m","mountPath":"/models"}]}],"volumes":[{"name":"m","persistentVolumeClaim":{"claimName":"model-store"}}]}}'
kubectl -n idea-validator cp scorer-lora-q4_k_m.gguf loader:/models/scorer-lora.gguf
kubectl -n idea-validator delete pod loader
kubectl -n idea-validator scale deploy/model-server --replicas=1
# point the scorer at it (k8s/base/configmap.yaml): SCORER_PROVIDER: finetuned   SCORER_FALLBACK: hosted   then restart the scorer
```
The scorer chain is: fine-tuned model -> validate against the schema -> retry once -> hosted fallback (logged) -> abstain.
Requests and limits in `k8s/base/model-server.yaml` are placeholders: measure with `kubectl top pod -l app=model-server` while
scoring, then replace them and say so in the report.

## 5. Evaluate (the comparison table the report needs)
```bash
cp jobs/finetune/systems.example.json jobs/finetune/systems.json      # edit URLs/models; ollama pull qwen2.5:1.5b for the base model
python jobs/finetune/compare_models.py --test jobs/finetune/out/test_examples.jsonl --systems jobs/finetune/systems.json --out docs/finetune-comparison
```
Produces `docs/finetune-comparison.md`: MAE vs human score, share within 1 point, valid-JSON rate, share of real evidence ids,
latency and cost per score, for base / fine-tuned / hosted, and the example where fine-tuning did **not** help (explain why in the report).
The test rows are hand-checked and come from ideas the model never trained on. With few test rows the table is noisy: say so.
