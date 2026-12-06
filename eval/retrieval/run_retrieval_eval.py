"""Retrieval quality on hand-written queries (description M6: at least 20). Measures recall@5, MRR and nDCG@5.

  queries.jsonl   one row per query: {"id","query","relevant":["card_id",...],"niche":null}
                  WRITE THESE BY HAND from the real cards (open the snapshot, pick a card, write the question a student
                  would ask, list every card that answers it). queries.template.jsonl shows the format.

  python eval/retrieval/run_retrieval_eval.py --cards services/kb/data/cards_snapshot.jsonl            # keyword only, in-process
  python eval/retrieval/run_retrieval_eval.py --kb-url http://localhost:8001                           # the live KB (hybrid if VECTOR_BACKEND=chroma)
  python eval/retrieval/run_retrieval_eval.py --cards ... --kb-url ... --out eval/results/retrieval.json  # both, side by side (ADR 0003 numbers)
  python eval/retrieval/run_retrieval_eval.py --cards ... --gate eval/retrieval_baseline.json            # CI gate: exit 1 if recall@5 dropped
  python eval/retrieval/run_retrieval_eval.py --cards ... --write-baseline eval/retrieval_baseline.json
"""

from __future__ import annotations

import argparse
import json
import math
import sys
from collections.abc import Callable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
MIN_QUERIES = 20
Search = Callable[[str, str | None], list[str]]     # (query, niche) -> ranked card ids (one per card)


def recall_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    return len(set(ranked[:k]) & relevant) / len(relevant) if relevant else 0.0


def reciprocal_rank(ranked: list[str], relevant: set[str]) -> float:
    return next((1.0 / (i + 1) for i, c in enumerate(ranked) if c in relevant), 0.0)


def ndcg_at_k(ranked: list[str], relevant: set[str], k: int) -> float:
    dcg = sum(1.0 / math.log2(i + 2) for i, c in enumerate(ranked[:k]) if c in relevant)
    ideal = sum(1.0 / math.log2(i + 2) for i in range(min(len(relevant), k)))
    return dcg / ideal if ideal else 0.0


def evaluate(search: Search, queries: list[dict], k: int = 5) -> dict:
    per, misses = [], []
    for q in queries:
        rel = set(q["relevant"])
        ranked = search(q["query"], q.get("niche"))
        per.append((recall_at_k(ranked, rel, k), reciprocal_rank(ranked, rel), ndcg_at_k(ranked, rel, k)))
        if per[-1][0] == 0:
            misses.append({"id": q["id"], "query": q["query"], "expected": sorted(rel), "got": ranked[:k]})
    n = len(per) or 1
    return {"n_queries": len(per), f"recall_at_{k}": round(sum(p[0] for p in per) / n, 3),
            "mrr": round(sum(p[1] for p in per) / n, 3), f"ndcg_at_{k}": round(sum(p[2] for p in per) / n, 3), "misses": misses}


def load_queries(path: Path) -> list[dict]:
    rows = [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    bad = [r.get("id") for r in rows if not r.get("query") or not r.get("relevant") or str(r.get("id", "")).startswith("TEMPLATE")]
    if bad:
        raise ValueError(f"queries without a query/relevant list or still TEMPLATE rows: {bad}")
    return rows


def keyword_search(cards_path: Path, k: int = 5) -> Search:
    """In-process keyword (BM25) search over the snapshot. Imports the KB code directly: no server needed."""
    sys.path[:0] = [str(ROOT / "services" / "kb"), str(ROOT / "libs" / "common")]
    from idv_common.schemas import IdeaCard
    from kb.index import HybridIndex
    from kb.service import IngestRequest, KnowledgeBase, SearchRequest
    from kb.store import CardStore

    kb = KnowledgeBase(CardStore(""), HybridIndex(None, None))
    cards = [IdeaCard.model_validate_json(line) for line in cards_path.read_text().splitlines() if line.strip()]
    kb.ingest(IngestRequest(cards=cards, source="eval"))

    def search(query: str, niche: str | None) -> list[str]:
        return [i.card_id for i in kb.search(SearchRequest(query=query, k=k, niche=niche)).items]
    return search


def http_search(base: str, k: int = 5) -> Search:
    import httpx

    def search(query: str, niche: str | None) -> list[str]:
        r = httpx.post(f"{base.rstrip('/')}/search", json={"query": query, "k": k, **({"niche": niche} if niche else {})}, timeout=60)
        r.raise_for_status()
        return [i["card_id"] for i in r.json()["items"]]
    return search


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--queries", default=str(ROOT / "eval/retrieval/queries.jsonl"))
    ap.add_argument("--cards", default="")
    ap.add_argument("--kb-url", default="")
    ap.add_argument("-k", type=int, default=5)
    ap.add_argument("--out", default="")
    ap.add_argument("--gate", default="", help="baseline json; exit 1 if recall@k drops by more than --tolerance")
    ap.add_argument("--tolerance", type=float, default=0.02)
    ap.add_argument("--write-baseline", default="")
    ap.add_argument("--allow-fewer", action="store_true", help="allow < 20 queries (tests only)")
    a = ap.parse_args(argv)
    if not a.cards and not a.kb_url:
        ap.error("give --cards (keyword, in-process) and/or --kb-url (live KB)")
    qpath = Path(a.queries)
    if not qpath.is_file():
        print(f"{qpath} not found: write >= {MIN_QUERIES} queries by hand (see queries.template.jsonl)", file=sys.stderr)
        return 1
    try:
        queries = load_queries(qpath)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    if len(queries) < MIN_QUERIES and not a.allow_fewer:
        print(f"only {len(queries)} queries; the assignment needs at least {MIN_QUERIES}", file=sys.stderr)
        return 1
    result: dict[str, dict] = {}
    if a.cards:
        result["keyword"] = evaluate(keyword_search(Path(a.cards), a.k), queries, a.k)
    if a.kb_url:
        result["live_kb"] = evaluate(http_search(a.kb_url, a.k), queries, a.k)
    key = f"recall_at_{a.k}"
    for name, r in result.items():
        print(f"{name:9s} n={r['n_queries']}  recall@{a.k}={r[key]}  MRR={r['mrr']}  nDCG@{a.k}={r[f'ndcg_at_{a.k}']}  misses={len(r['misses'])}")
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(result, indent=2))
    main_run = result.get("keyword") or result["live_kb"]
    if a.write_baseline:
        Path(a.write_baseline).write_text(json.dumps({key: main_run[key], "mrr": main_run["mrr"], "n_queries": main_run["n_queries"]}, indent=2) + "\n")
        print(f"baseline written to {a.write_baseline}")
    if a.gate:
        base = json.loads(Path(a.gate).read_text())
        if main_run[key] < base[key] - a.tolerance:
            print(f"RETRIEVAL GATE FAILED: recall@{a.k} {main_run[key]} < baseline {base[key]} - {a.tolerance}", file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
