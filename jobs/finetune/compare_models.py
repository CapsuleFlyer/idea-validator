"""Compare base, fine-tuned and hosted models on the HAND-CHECKED test rows (Guide 6.3) in one table:
agreement with the human score (MAE, share within 1 point), valid-JSON rate, share of cited evidence ids that are real,
latency and cost per score. Also finds a case where fine-tuning did NOT help (required in the report).

    python jobs/finetune/compare_models.py --test jobs/finetune/out/test_examples.jsonl \
        --systems jobs/finetune/systems.json --out docs/finetune-comparison

systems.json: [{"name": "base",      "url": "http://localhost:11434/v1", "model": "qwen2.5:1.5b",   "anchors": true},
               {"name": "finetuned", "url": "http://localhost:8080/v1",  "model": "scorer-lora",    "anchors": false},
               {"name": "hosted",    "url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-20b", "key_env": "LLM_API_KEY",
                "anchors": true, "usd_per_mtok_in": 0.1, "usd_per_mtok_out": 0.5}]
`anchors`: the base and hosted models get the rubric anchors in the prompt (they have never seen the rubric); the fine-tuned
model has it baked in, which is the point of fine-tuning (shorter prompt, cheaper, more consistent).
MAE and 'within 1' are computed over VALID replies only; read them together with the valid-JSON rate.
Raw replies are saved per system (<out>_raw_<name>.jsonl) so the table can be rebuilt without calling the models again (--from-raw).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import statistics
import time
from pathlib import Path

from ftcommon import read_jsonl, rubrics, write_jsonl


def score_rows(rows: list[dict]) -> dict:
    """rows: {example_id, human, pred (float|None), valid, cited (int), real (int), latency_ms, cost_usd}. Pure; tested."""
    n = len(rows)
    ok = [r for r in rows if r["valid"] and r["pred"] is not None]
    err = [abs(r["pred"] - r["human"]) for r in ok]
    cited = sum(r["cited"] for r in rows)
    return {"n": n, "valid_json_rate": round(len(ok) / n, 3) if n else 0.0,
            "mae": round(statistics.fmean(err), 3) if err else None,
            "within_1": round(sum(e <= 1 for e in err) / len(err), 3) if err else None,
            "real_evidence_id_share": round(sum(r["real"] for r in rows) / cited, 3) if cited else None,
            "latency_ms_mean": round(statistics.fmean(r["latency_ms"] for r in rows)) if rows else None,
            "cost_usd_per_score": round(statistics.fmean(r["cost_usd"] for r in rows), 6) if rows else None}


def worst_regression(base: list[dict], tuned: list[dict]) -> dict | None:
    """The example where the fine-tuned model is furthest from the human score compared with the base model
    (an invalid reply counts as an error of 5). This is the 'one case where fine-tuning did not help'."""
    def err(r):
        return abs(r["pred"] - r["human"]) if r["valid"] and r["pred"] is not None else 5.0
    b = {r["example_id"]: r for r in base}
    diffs = [(err(t) - err(b[t["example_id"]]), t, b[t["example_id"]]) for t in tuned if t["example_id"] in b]
    if not diffs:
        return None
    d, t, o = max(diffs, key=lambda x: x[0])
    return {"example_id": t["example_id"], "dimension": t.get("dimension"), "human": t["human"], "base_pred": o["pred"],
            "finetuned_pred": t["pred"], "extra_error": d} if d > 0 else None


async def run_system(spec: dict, examples: list[dict], rub: dict) -> list[dict]:
    from idv_common.llm import LLMError, OpenAICompatLLM, parse_json
    from idv_common.schemas import EvidenceItem, IdeaIn, ScoreRequest, StudentProfile
    from pydantic import ValidationError
    from scorer.prompt import system_prompt, user_prompt
    from scorer.service import RawScore
    key = os.environ.get(spec.get("key_env", ""), None) if spec.get("key_env") else None
    client = OpenAICompatLLM(spec["url"], spec["model"], key, name=spec["name"], timeout=spec.get("timeout", 120.0), max_retries=2)
    out = []
    for ex in examples:
        req = ScoreRequest(dimension=ex["dimension"], idea=IdeaIn.model_validate(ex["idea"]),
                           evidence=[EvidenceItem.model_validate(e) for e in ex["evidence"]],
                           profile=StudentProfile.model_validate(ex["profile"]) if ex.get("profile") else None,
                           features=ex.get("features") or {})
        r = next(v for k, v in rub.items() if str(k) == ex["dimension"])
        known = {e.evidence_id for e in req.evidence}
        rec = {"example_id": ex["example_id"], "dimension": ex["dimension"], "human": ex["label"]["score"], "pred": None,
               "valid": False, "cited": 0, "real": 0, "latency_ms": 0, "cost_usd": 0.0, "raw": None}
        t0 = time.time()
        try:
            res = await client.complete_json(system_prompt(r, with_anchors=spec.get("anchors", True)), user_prompt(req))
            rec["latency_ms"] = round((time.time() - t0) * 1000)
            rec["raw"] = res.text
            rec["cost_usd"] = (res.tokens_in * spec.get("usd_per_mtok_in", 0.0) + res.tokens_out * spec.get("usd_per_mtok_out", 0.0)) / 1e6
            raw = RawScore.model_validate(parse_json(res.text))
            rec.update(pred=raw.score, valid=True, cited=len(raw.evidence_ids), real=sum(i in known for i in raw.evidence_ids))
        except (LLMError, ValidationError) as exc:
            rec["latency_ms"] = rec["latency_ms"] or round((time.time() - t0) * 1000)
            rec["error"] = type(exc).__name__
        out.append(rec)
    return out


def table(results: dict[str, dict]) -> str:
    cols = [("mae", "MAE vs human"), ("within_1", "within 1 point"), ("valid_json_rate", "valid JSON"),
            ("real_evidence_id_share", "real evidence ids"), ("latency_ms_mean", "latency ms"), ("cost_usd_per_score", "$ per score")]
    head = "| model | n | " + " | ".join(c[1] for c in cols) + " |\n|---|---|" + "---|" * len(cols) + "\n"
    return head + "".join(f"| {name} | {m['n']} | " + " | ".join(str(m[k]) for k, _ in cols) + " |\n" for name, m in results.items())


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--test", default="jobs/finetune/out/test_examples.jsonl")
    ap.add_argument("--systems", default="jobs/finetune/systems.json")
    ap.add_argument("--out", default="docs/finetune-comparison")
    ap.add_argument("--from-raw", action="store_true", help="rebuild the table from saved raw files, no model calls")
    a = ap.parse_args(argv)
    examples = read_jsonl(a.test)
    specs = json.loads(Path(a.systems).read_text())
    raw: dict[str, list[dict]] = {}
    for spec in specs:
        path = Path(f"{a.out}_raw_{spec['name']}.jsonl")
        if a.from_raw:
            raw[spec["name"]] = read_jsonl(path)
        else:
            raw[spec["name"]] = asyncio.run(run_system(spec, examples, rubrics()))
            write_jsonl(path, raw[spec["name"]])
    results = {name: score_rows(rows) for name, rows in raw.items()}
    md = f"# Model comparison on {len(examples)} hand-checked test examples\n\n{table(results)}\n"
    if "base" in raw and "finetuned" in raw:
        w = worst_regression(raw["base"], raw["finetuned"])
        md += ("## A case where fine-tuning did not help\n\n" + (json.dumps(w, indent=2) + "\n\nExplain WHY in the report (look at the evidence "
               "and the rubric anchors for this example).\n" if w else "No example where the fine-tuned model is worse than the base model.\n"))
    Path(f"{a.out}.md").write_text(md)
    Path(f"{a.out}.json").write_text(json.dumps(results, indent=2))
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
