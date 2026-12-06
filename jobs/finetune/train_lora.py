"""LoRA / QLoRA fine-tuning of a 1B-3B open model on the scoring rubric (Guide 6.2). Run on a free GPU
(Colab or Kaggle), NOT in CI and not on the cluster. Heavy libraries are imported lazily.

    pip install -q "transformers>=4.46" "trl>=0.12" "peft>=0.13" "datasets>=3" accelerate bitsandbytes
    python jobs/finetune/train_lora.py --train jobs/finetune/out/train.jsonl --val jobs/finetune/out/val.jsonl \
        --out jobs/finetune/out/model --base Qwen/Qwen2.5-1.5B-Instruct --epochs 3 --rank 16 --lr 2e-4 --batch-size 4 [--qlora]

What it does: trains a LoRA adapter on the chat-format rows (loss on the whole conversation; the system and user text are
identical every time, so the model mostly learns the JSON answer), evaluates on the validation split every epoch, writes
  <out>/run_settings.json   every setting (rank, lr, epochs, batch size...) and library versions: copy into docs/finetune-settings.md
  <out>/training_log.json   train and validation loss per logging step: the loss curve for the report
  <out>/adapter/            the LoRA adapter
  <out>/merged/             adapter merged into the base model (what you serve), unless --no-merge
Do NOT commit weights: publish <out>/merged (or its GGUF) as a GitHub release asset or in a registry.

Quantising for CPU serving (llama.cpp), after merging:
    python convert_hf_to_gguf.py <out>/merged --outfile scorer-lora-f16.gguf --outtype f16
    ./llama-quantize scorer-lora-f16.gguf scorer-lora-q4_k_m.gguf Q4_K_M
"""

from __future__ import annotations

import argparse
import inspect
import json
import time
from dataclasses import asdict, dataclass
from pathlib import Path


@dataclass
class Settings:
    base: str = "Qwen/Qwen2.5-1.5B-Instruct"
    rank: int = 16
    alpha: int = 32
    dropout: float = 0.05
    lr: float = 2e-4
    epochs: float = 3
    batch_size: int = 4
    grad_accum: int = 4
    max_len: int = 1536
    warmup_ratio: float = 0.03
    seed: int = 7
    qlora: bool = False
    target_modules: tuple[str, ...] = ("q_proj", "k_proj", "v_proj", "o_proj", "gate_proj", "up_proj", "down_proj")


def pick_kwargs(cls, wanted: dict, aliases: dict[str, str]) -> dict:
    """Build kwargs for a library class whose argument names changed between versions (TRL renamed several):
    use the first name each alias list says exists in the installed version. Pure; tested without TRL."""
    params = set(inspect.signature(cls).parameters)
    out = {}
    for key, value in wanted.items():
        for candidate in (key, *[a for a in aliases.get(key, "").split("|") if a]):
            if candidate in params:
                out[candidate] = value
                break
    return out


ALIASES = {"max_length": "max_seq_length", "eval_strategy": "evaluation_strategy"}


def train(args: argparse.Namespace) -> None:
    import torch
    from datasets import load_dataset
    from peft import LoraConfig
    from transformers import AutoModelForCausalLM, AutoTokenizer, BitsAndBytesConfig
    from trl import SFTConfig, SFTTrainer

    s = Settings(base=args.base, rank=args.rank, alpha=args.alpha, lr=args.lr, epochs=args.epochs,
                 batch_size=args.batch_size, grad_accum=args.grad_accum, max_len=args.max_len, qlora=args.qlora, seed=args.seed)
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    data = load_dataset("json", data_files={"train": args.train, "validation": args.val})
    tok = AutoTokenizer.from_pretrained(s.base)
    if tok.pad_token is None:
        tok.pad_token = tok.eos_token
    bf16 = torch.cuda.is_available() and torch.cuda.is_bf16_supported()
    quant = BitsAndBytesConfig(load_in_4bit=True, bnb_4bit_quant_type="nf4", bnb_4bit_compute_dtype=torch.bfloat16 if bf16 else torch.float16,
                               bnb_4bit_use_double_quant=True) if s.qlora else None
    model = AutoModelForCausalLM.from_pretrained(s.base, quantization_config=quant, device_map="auto",
                                                 torch_dtype=None if quant else (torch.bfloat16 if bf16 else torch.float16))
    lora = LoraConfig(r=s.rank, lora_alpha=s.alpha, lora_dropout=s.dropout, target_modules=list(s.target_modules),
                      task_type="CAUSAL_LM", bias="none")
    wanted = dict(output_dir=str(out / "checkpoints"), num_train_epochs=s.epochs, per_device_train_batch_size=s.batch_size,
                  per_device_eval_batch_size=s.batch_size, gradient_accumulation_steps=s.grad_accum, learning_rate=s.lr,
                  lr_scheduler_type="cosine", warmup_ratio=s.warmup_ratio, logging_steps=5, eval_strategy="epoch",
                  save_strategy="no", bf16=bf16, fp16=not bf16, max_length=s.max_len, seed=s.seed, report_to="none")
    cfg = SFTConfig(**pick_kwargs(SFTConfig, wanted, ALIASES))
    trainer_kwargs = pick_kwargs(SFTTrainer, {"model": model, "args": cfg, "train_dataset": data["train"],
                                              "eval_dataset": data["validation"], "peft_config": lora,
                                              "processing_class": tok}, {"processing_class": "tokenizer"})
    started = time.time()
    trainer = SFTTrainer(**trainer_kwargs)
    trainer.train()
    elapsed = round(time.time() - started)
    metrics = trainer.evaluate()
    trainer.model.save_pretrained(out / "adapter")
    tok.save_pretrained(out / "adapter")
    (out / "training_log.json").write_text(json.dumps(trainer.state.log_history, indent=2))
    import peft
    import transformers
    import trl
    (out / "run_settings.json").write_text(json.dumps({
        **asdict(s), "train_rows": len(data["train"]), "val_rows": len(data["validation"]), "seconds": elapsed,
        "final_eval": metrics, "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else "cpu",
        "versions": {"transformers": transformers.__version__, "trl": trl.__version__, "peft": peft.__version__, "torch": torch.__version__}},
        indent=2, default=list))
    print("final validation:", metrics, f"| {elapsed}s")
    if not args.no_merge:
        merge(s.base, out / "adapter", out / "merged")


def merge(base: str, adapter: Path, dest: Path) -> None:
    """Merge the adapter into the full-precision base model (QLoRA adapters merge into the fp16 base)."""
    import torch
    from peft import PeftModel
    from transformers import AutoModelForCausalLM, AutoTokenizer
    model = AutoModelForCausalLM.from_pretrained(base, torch_dtype=torch.float16, device_map="cpu")
    merged = PeftModel.from_pretrained(model, str(adapter)).merge_and_unload()
    merged.save_pretrained(dest)
    AutoTokenizer.from_pretrained(base).save_pretrained(dest)
    print(f"merged model saved to {dest}")


def main(argv: list[str] | None = None) -> int:
    d = Settings()
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--train", default="jobs/finetune/out/train.jsonl")
    ap.add_argument("--val", default="jobs/finetune/out/val.jsonl")
    ap.add_argument("--out", default="jobs/finetune/out/model")
    ap.add_argument("--base", default=d.base)
    ap.add_argument("--rank", type=int, default=d.rank)
    ap.add_argument("--alpha", type=int, default=d.alpha)
    ap.add_argument("--lr", type=float, default=d.lr)
    ap.add_argument("--epochs", type=float, default=d.epochs)
    ap.add_argument("--batch-size", type=int, default=d.batch_size)
    ap.add_argument("--grad-accum", type=int, default=d.grad_accum)
    ap.add_argument("--max-len", type=int, default=d.max_len)
    ap.add_argument("--seed", type=int, default=d.seed)
    ap.add_argument("--qlora", action="store_true", help="4-bit QLoRA (needs bitsandbytes; fits a 3B model on a free T4)")
    ap.add_argument("--no-merge", action="store_true")
    train(ap.parse_args(argv))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
