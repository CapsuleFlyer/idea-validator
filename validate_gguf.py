"""Validate a locally served GGUF scorer on the held-out test rows (jobs/finetune/data/test.jsonl).

Start a server first (see the commands in the chat), then from the repo root:
    python3 validate_gguf.py --url http://localhost:8080/v1 --model scorer-lora

Standard library only. Uses the same system/user text the model was trained on (no rubric anchors),
temperature 0 and JSON mode, like services/scorer does for the fine-tuned provider.
"""
import argparse
import json
import re
import statistics
import time
import urllib.error
import urllib.request
from collections import defaultdict
from pathlib import Path

ID_RE = re.compile(r"\[([A-Za-z0-9_\-]+#c\d+)\]")


def read_jsonl(p):
    return [json.loads(l) for l in Path(p).read_text(encoding="utf-8").splitlines() if l.strip()]


def extract_json(text):
    t = text.strip()
    t = re.sub(r"^```(?:json)?|```$", "", t, flags=re.M).strip()
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        a, b = t.find("{"), t.rfind("}")
        if a >= 0 and b > a:
            try:
                return json.loads(t[a:b + 1])
            except json.JSONDecodeError:
                return None
    return None


def check_schema(o):
    """Returns (ok, why). Same fields the scorer requires: score 0-5, confidence 0-1, evidence_ids list, reason str."""
    if not isinstance(o, dict):
        return False, "not an object"
    s = o.get("score")
    if isinstance(s, bool) or not isinstance(s, (int, float)):
        return False, "no numeric score"
    if not 0 <= s <= 5:
        return False, "score out of range"
    c = o.get("confidence")
    if c is not None and (isinstance(c, bool) or not isinstance(c, (int, float)) or not 0 <= c <= 1):
        return False, "bad confidence"
    if not isinstance(o.get("evidence_ids", []), list):
        return False, "evidence_ids not a list"
    return True, ""


def call(url, model, messages, json_mode, max_tokens, timeout):
    payload = {"model": model, "messages": messages, "temperature": 0.0, "max_tokens": max_tokens}
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    req = urllib.request.Request(url.rstrip("/") + "/chat/completions", data=json.dumps(payload).encode(),
                                 headers={"Content-Type": "application/json"})
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        body = json.loads(r.read())
    return body["choices"][0]["message"]["content"], (time.time() - t0) * 1000, body.get("usage", {})


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--url", default="http://localhost:8080/v1")
    ap.add_argument("--model", default="scorer-lora")
    ap.add_argument("--test", default="jobs/finetune/data/test.jsonl")
    ap.add_argument("--meta", default="jobs/finetune/data/test_meta.jsonl")
    ap.add_argument("--out", default="gguf_validation.json")
    ap.add_argument("--no-json-mode", action="store_true")
    ap.add_argument("--max-tokens", type=int, default=300)
    ap.add_argument("--timeout", type=float, default=120)
    ap.add_argument("--limit", type=int, default=0)
    a = ap.parse_args()

    rows, meta = read_jsonl(a.test), read_jsonl(a.meta)
    if a.limit:
        rows, meta = rows[:a.limit], meta[:a.limit]
    res = []
    for i, (row, m) in enumerate(zip(rows, meta)):
        msgs = row["messages"]
        gold = json.loads(msgs[2]["content"])
        supplied = set(ID_RE.findall(msgs[1]["content"]))
        r = {"i": i, "dimension": m["dimension"], "gold": float(gold["score"]), "gold_ids": len(gold.get("evidence_ids", [])),
             "valid": False, "pred": None, "cited": 0, "real": 0, "latency_ms": None, "why": "", "raw": ""}
        try:
            text, ms, usage = call(a.url, a.model, msgs[:2], not a.no_json_mode, a.max_tokens, a.timeout)
            r.update(raw=text, latency_ms=ms, tokens_out=usage.get("completion_tokens"))
            obj = extract_json(text)
            ok, why = check_schema(obj) if obj is not None else (False, "invalid JSON")
            r["why"] = why
            if ok:
                ids = obj.get("evidence_ids", [])
                r.update(valid=True, pred=float(obj["score"]), cited=len(ids), real=sum(x in supplied for x in ids))
        except (urllib.error.URLError, TimeoutError, ConnectionError) as e:
            r["why"] = f"request failed: {e}"
        res.append(r)
        print(f"{i+1:>2}/{len(rows)} {r['dimension']:<16} gold={r['gold']:<4} pred={r['pred']}  {r['why']}")

    ok = [r for r in res if r["valid"]]
    err = [abs(r["pred"] - r["gold"]) for r in ok]
    cited = sum(r["cited"] for r in res)
    mean_gold = statistics.fmean(r["gold"] for r in res)
    naive = statistics.fmean(abs(r["gold"] - mean_gold) for r in res)
    per_dim = defaultdict(list)
    for r in ok:
        per_dim[r["dimension"]].append(abs(r["pred"] - r["gold"]))
    lat = [r["latency_ms"] for r in res if r["latency_ms"]]
    summary = {
        "n": len(res),
        "valid_json_rate": round(len(ok) / len(res), 3),
        "mae": round(statistics.fmean(err), 3) if err else None,
        "within_1": round(sum(e <= 1 for e in err) / len(err), 3) if err else None,
        "naive_always_mean_mae": round(naive, 3),
        "evidence_ids_cited_total": cited,
        "real_evidence_id_share": round(sum(r["real"] for r in res) / cited, 3) if cited else None,
        "empty_evidence_ids_rate": round(sum(r["cited"] == 0 for r in ok) / len(ok), 3) if ok else None,
        "gold_rows_that_cite_ids": sum(r["gold_ids"] > 0 for r in res),
        "mae_by_dimension": {k: round(statistics.fmean(v), 2) for k, v in sorted(per_dim.items())},
        "latency_ms_mean": round(statistics.fmean(lat)) if lat else None,
    }
    Path(a.out).write_text(json.dumps({"summary": summary, "rows": res}, indent=2))
    print("\n" + json.dumps(summary, indent=2))
    if summary["valid_json_rate"] < 0.5:
        print("\nWARNING: most replies are not valid scores. This looks like an UNTUNED base model, "
              "or the server is not using the model's chat template.")
    if cited == 0:
        print("\nNOTE: the model never cites evidence ids, so 'real evidence id share' is vacuous (0 of 0).")


if __name__ == "__main__":
    main()
