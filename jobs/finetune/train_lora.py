"""LoRA/QLoRA training skeleton (run on Colab or Kaggle, NOT in CI). Fill in and record the
settings (rank, learning rate, epochs, batch size) in docs/finetune-settings.md.

    pip install unsloth trl peft datasets
TODO(team): load a 1B-3B open model, train on jobs/finetune/out/train.jsonl, watch validation loss,
merge the adapter, optionally quantise to GGUF, publish as a release asset (do NOT commit weights),
then serve with llama.cpp/Ollama in the model-server container (k8s/base/model-server.yaml).
"""
raise SystemExit("not implemented: see the TODO above and Guide section 6.2")
