"""Draft the fine-tuning examples from the knowledge-base cards (Guide 6.1, steps 1-2).

    # deterministic, no network: for testing the pipeline ONLY (the teacher is the scorer's heuristic)
    python jobs/finetune/draft_labels.py --cards services/kb/data/seed_cards.jsonl --offline --out jobs/finetune/out/examples.jsonl
    # real drafting with a hosted OpenAI-compatible model (Groq); needs LLM_API_KEY
    LLM_API_KEY=... python jobs/finetune/draft_labels.py --cards <kb snapshot>.jsonl --out jobs/finetune/out/examples.jsonl
    # coverage of dimension x score level and how many rows are hand-checked
    python jobs/finetune/draft_labels.py --report jobs/finetune/out/examples.jsonl

Every row is written with "checked": false. Check >= 60 by hand with check_labels.py.
An example = (idea, evidence chunks, dimension) plus the profile and computed features the
scorer prompt shows at inference. Evidence ids are real chunk ids (`<card_id>#c<n>`).
Labels made with --offline are marked label_source "offline-heuristic": they say nothing about
model quality, and build_dataset.py warns when they are used.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import random
import sys
import time
from collections import Counter

from ftcommon import DIMENSIONS, LEVELS, level, read_jsonl, rubrics, write_jsonl

GOALS = ["startup", "portfolio", "course_project"]
SKILLS = ["python", "react", "sql", "docker", "ml", "javascript", "flask"]
HOURS = [2, 5, 10, 20, 40]          # wide range on purpose: feasibility needs every score level
WEEKS = [4, 8, 12, 16]


def evidence_pool(cards: list[dict], size: int = 120, overlap: int = 20) -> dict[str, list]:
    """card id -> its EvidenceItems (one per chunk; chunk ids keep the card id)."""
    from idv_common.schemas import EvidenceItem
    from kb.chunk import chunk_card
    pool: dict[str, list] = {}
    for c in cards:
        text = c.get("text") or f"{c.get('summary', '')} {c.get('problem', '')}"
        pool[c["id"]] = [
            EvidenceItem(evidence_id=ch.chunk_id, card_id=c["id"], quote=ch.text, source=c["source"],
                         url=c["url"], name=c.get("name"), stage=c.get("stage"),
                         funding_usd=c.get("funding_usd"), published_at=c.get("published_at"))
            for ch in chunk_card(c["id"], text, size, overlap)]
    return pool


def features_for(dim: str, idea, profile, evidence, rng: random.Random) -> dict[str, float]:
    import agents.features as F
    if dim == "demand_pain":
        return F.demand_features(evidence, rng.choice([0.0, 0.1, 0.3, 0.5]))
    if dim in ("competition", "differentiation"):
        return F.competition_features(evidence, idea, rng.choice([0.0, 0.2, 0.5]))
    if dim == "feasibility":
        return F.feasibility_features(idea, profile)
    if dim == "risk":
        return F.risk_features(idea)
    return F.learning_features(idea, profile)


def make_profile(card: dict, rng: random.Random):
    from idv_common.schemas import StudentProfile
    return StudentProfile(
        skills=rng.sample(SKILLS, rng.randint(1, 3)), hours_per_week=rng.choice(HOURS),
        weeks_available=rng.choice(WEEKS), team_size=rng.choice([1, 1, 2, 3]),
        compute=rng.choice(["laptop", "laptop", "free_gpu"]), goal=rng.choice(GOALS),
        interests=list(card.get("niche_tags") or [])[:2])


def build_requests(cards: list[dict], per_dimension: int, seed: int, max_rounds: int = 25):
    """Yield (idea_id, ScoreRequest) pairs. One round = every card once with a fresh profile and
    a fresh evidence subset, scored on all six dimensions, until each dimension has enough rows."""
    from agents.features import jaccard, tokens
    from idv_common.schemas import IdeaIn, ScoreRequest
    rng = random.Random(seed)
    pool = evidence_pool(cards)
    card_tokens = {c["id"]: tokens(f"{c['name']} {c.get('summary', '')} {c.get('problem', '')}") for c in cards}
    # Real cards include junk (a repo called "ft"). Keep only cards that make a valid idea, and draw just as many
    # as the rows we need: each chosen card is scored on all six dimensions, so N cards give N rows per dimension.
    usable = [c for c in cards if len(c["name"].strip()) >= 3
              and len(f"{c.get('summary', '')} {c.get('problem', '')}".strip()) >= 10]
    chosen = rng.sample(usable, min(len(usable), per_dimension))
    out = []
    for _ in range(max_rounds):
        if len(out) >= per_dimension:
            break
        for c in chosen:
            idea = IdeaIn(title=c["name"][:120], description=f"{c.get('summary', '')} {c.get('problem', '')}".strip()[:4000]
                          or c["name"] + " idea", niche=(c.get("niche_tags") or [None])[0])
            ranked = sorted((o for o in cards if o["id"] != c["id"]),
                            key=lambda o: -jaccard(card_tokens[c["id"]], card_tokens[o["id"]]))
            near = ranked[:12]
            k = rng.randint(1, min(6, len(near))) if near else 0
            if not k:
                continue
            ev = [e for o in rng.sample(near, k) for e in pool[o["id"]][:1]]
            profile = make_profile(c, rng)
            out.append((c["id"], idea, profile, ev))
    reqs = []
    for idea_id, idea, profile, ev in out:
        for dim in DIMENSIONS:
            reqs.append((idea_id, ScoreRequest(dimension=dim, idea=idea, evidence=ev, profile=profile,
                                               features=features_for(dim, idea, profile, ev, rng))))
    return reqs


def offline_label(req) -> dict:
    """Heuristic teacher (tests only). Mirrors StubProvider in services/scorer."""
    from scorer.service import heuristic_score
    score, conf = heuristic_score(req.dimension, req.features, len(req.evidence))
    return {"score": score, "confidence": round(conf, 2),
            "evidence_ids": [e.evidence_id for e in req.evidence[:3]],
            "reason": f"heuristic on features {sorted(req.features)}"}


async def hosted_label(req, rubric, client, retries: int = 1) -> dict | None:
    """One call to the hosted teacher using the rubric prompt WITH anchors. None if unusable."""
    from idv_common.llm import LLMError, parse_json
    from pydantic import ValidationError
    from scorer.prompt import system_prompt, user_prompt
    from scorer.service import RawScore
    for _ in range(retries + 1):
        try:
            res = await client.complete_json(system_prompt(rubric, with_anchors=True), user_prompt(req))
            raw = RawScore.model_validate(parse_json(res.text))
        except (LLMError, ValidationError):
            continue
        known = {e.evidence_id for e in req.evidence}
        ids = [i for i in raw.evidence_ids if i in known]
        if not ids:
            continue
        return {"score": raw.score, "confidence": raw.confidence, "evidence_ids": ids, "reason": raw.reason}
    return None


def make_example(n: int, idea_id: str, req, label: dict, source: str, rubric_id: str) -> dict:
    return {"example_id": f"ex_{n:05d}", "idea_id": idea_id, "dimension": str(req.dimension),
            "idea": req.idea.model_dump(mode="json"), "profile": req.profile.model_dump(mode="json"),
            "features": req.features, "evidence": [e.model_dump(mode="json") for e in req.evidence],
            "label": label, "label_source": source, "rubric_version": rubric_id, "checked": False}


def coverage(examples: list[dict]) -> dict:
    grid = {d: Counter(level(e["label"]["score"]) for e in examples if e["dimension"] == d) for d in DIMENSIONS}
    checked = [e for e in examples if e.get("checked")]
    return {"total": len(examples), "checked": len(checked),
            "checked_by_dimension": dict(Counter(e["dimension"] for e in checked)),
            "grid": {d: {lv: grid[d].get(lv, 0) for lv in LEVELS} for d in DIMENSIONS},
            "label_sources": dict(Counter(e.get("label_source", "?") for e in examples)),
            "ideas": len({e["idea_id"] for e in examples}),
            "empty_cells": [(d, lv) for d in DIMENSIONS for lv in LEVELS if not grid[d].get(lv)]}


def format_coverage(cov: dict) -> str:
    lines = [f"examples {cov['total']} | ideas {cov['ideas']} | hand-checked {cov['checked']} (need >= 60)",
             f"label sources: {cov['label_sources']}", "", f"{'dimension':<16}" + "".join(f"{lv:>5}" for lv in LEVELS)]
    lines += [f"{d:<16}" + "".join(f"{cov['grid'][d][lv]:>5}" for lv in LEVELS) for d in DIMENSIONS]
    if cov["empty_cells"]:
        lines.append(f"\nempty dimension x level cells (need examples or a note in the report): {len(cov['empty_cells'])}")
    return "\n".join(lines)


async def _draft(reqs, rub, offline: bool, limit: int | None, sleep: float) -> list[dict]:
    client = None
    if not offline:
        from idv_common.llm import OpenAICompatLLM
        key = os.environ.get("LLM_API_KEY")
        if not key:
            raise SystemExit("LLM_API_KEY is not set (use --offline to test the pipeline without a model)")
        model = os.environ.get("LLM_MODEL", "openai/gpt-oss-20b")
        client = OpenAICompatLLM(os.environ.get("LLM_BASE_URL", "https://api.groq.com/openai/v1"), model, key,
                                 name="teacher", timeout=60.0, max_retries=3)
        source = f"hosted:{model}"
    else:
        source = "offline-heuristic"
    out: list[dict] = []
    for idea_id, req in reqs[: limit or None]:
        rubric = rub[req.dimension]
        label = offline_label(req) if offline else await hosted_label(req, rubric, client)
        if label is None:
            continue
        out.append(make_example(len(out), idea_id, req, label, source, rubric.id))
        if not offline and sleep:
            time.sleep(sleep)             # stay inside the free-tier rate limit
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cards", help="JSONL idea cards (the KB snapshot)")
    ap.add_argument("--out", default="jobs/finetune/out/examples.jsonl")
    ap.add_argument("--rubrics", default=None)
    ap.add_argument("--per-dimension", type=int, default=70, help="rows per dimension (6 dims; 300 total needs >= 50)")
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--offline", action="store_true", help="heuristic labels, no network (pipeline test only)")
    ap.add_argument("--limit", type=int, default=None, help="draft only the first N (try 10 before spending quota)")
    ap.add_argument("--sleep", type=float, default=2.0, help="seconds between hosted calls")
    ap.add_argument("--report", metavar="EXAMPLES", help="print coverage of an existing examples file and exit")
    a = ap.parse_args(argv)
    if a.report:
        print(format_coverage(coverage(read_jsonl(a.report))))
        return 0
    if not a.cards:
        ap.error("--cards is required")
    cards = read_jsonl(a.cards)
    reqs = build_requests(cards, a.per_dimension, a.seed)
    examples = asyncio.run(_draft(reqs, rubrics(a.rubrics), a.offline, a.limit, a.sleep))
    write_jsonl(a.out, examples)
    cov = coverage(examples)
    print(format_coverage(cov))
    if cov["total"] < 300:
        print(f"WARNING: only {cov['total']} examples; the spec needs >= 300. Add cards or raise --per-dimension.", file=sys.stderr)
    if a.offline:
        print("NOTE: offline labels come from a heuristic. Use them to test the pipeline, not to train the submitted model.", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
