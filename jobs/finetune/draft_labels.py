import argparse
import json
import os
import pathlib
import random
import re
import sys
import time

import requests
from ftcommon import DIMENSIONS

random.seed(11)

KB_URL = os.getenv("KB_URL", "http://localhost:8001")
KEY = os.getenv("LLM_API_KEY")
MODEL = os.getenv("DRAFT_MODEL", "openai/gpt-oss-120b")
DIMS = ["demand_pain", "competition", "differentiation", "feasibility", "risk", "learning"]

def load_rubric(d):
    raw = pathlib.Path(f"rubrics/{d}.yaml").read_text()
    m = re.search(r"^version:\s*(\d+)", raw, re.M)
    ver = f"{d}@v{m.group(1) if m else 1}"
    try:
        import yaml
        a = yaml.safe_load(raw).get("anchors", {})
        txt = " | ".join(f"{k}: {str(v)[:160]}" for k, v in a.items())
    except Exception:
        txt = raw[:600]
    return ver, txt

PROFILES = [
 {"skills": ["python"], "hours_per_week": 5, "weeks_available": 8, "team_size": 1, "compute": "laptop", "goal": "course_project", "interests": ["education"]},
 {"skills": ["python", "react"], "hours_per_week": 15, "weeks_available": 12, "team_size": 2, "compute": "free_gpu", "goal": "portfolio", "interests": ["devtools"]},
 {"skills": ["python", "ml"], "hours_per_week": 20, "weeks_available": 16, "team_size": 3, "compute": "paid", "goal": "startup", "interests": ["health"]},
]

def build_example(idea):
    q = f'{idea["name"]} {idea["text"][:200]}'
    for t in range(5):
        try:
            r = requests.post(f"{KB_URL}/search", json={"query": q, "k": 10}, timeout=30)
            r.raise_for_status()
            break
        except requests.exceptions.RequestException as e:
            print("kb retry", t, str(e)[:80], flush=True); time.sleep(5)
    else:
        raise RuntimeError("kb unreachable")
    ev, seen = [], set()
    for e in r.json()["items"]:
        if e["card_id"] == idea["id"] or e["card_id"] in seen:
            continue
        seen.add(e["card_id"])
        ev.append((e["evidence_id"], e["source"], e["quote"][:200]))
    n = random.choice([1, 2, 3, 5, 5])
    return f'{idea["name"]}: {idea["text"][:400]}', ev[:n]

SYS = ("You score a student project idea on six dimensions, each 0-5 (higher is better for the student), "
       "using the anchors given. Cite only evidence ids that are given. If evidence is thin or absent, give a low "
       "score and low confidence. Reply with JSON only: an object with keys " + ", ".join(DIMS) +
       ", each value {\"score\": number, \"confidence\": 0-1, \"evidence_ids\": [..], \"reason\": \"max 20 words\"}.")

class BadJSON(Exception):
    pass

def ask_once(user, temp):
    for attempt in range(8):
        try:
            r = requests.post("https://api.groq.com/openai/v1/chat/completions",
                headers={"Authorization": f"Bearer {KEY}"},
                json={"model": MODEL, "temperature": temp, "max_completion_tokens": 3000,
                      "reasoning_effort": "low",
                      "response_format": {"type": "json_object"},
                      "messages": [{"role": "system", "content": SYS}, {"role": "user", "content": user}]},
                timeout=120)
        except requests.exceptions.RequestException as e:
            print("net retry", attempt, str(e)[:80], flush=True); time.sleep(8); continue
        if r.status_code == 429:
            wait = float(r.headers.get("retry-after", 20)) + 2
            print("429 waiting", round(wait), "s", flush=True)
            if wait > 300:
                raise RuntimeError("daily limit reached, rerun later")
            time.sleep(wait); continue
        if r.status_code == 400 and "json_validate_failed" in r.text:
            raise BadJSON()
        if not r.ok:
            raise RuntimeError(f"{r.status_code}: {r.text[:300]}")
        try:
            return json.loads(r.json()["choices"][0]["message"]["content"])
        except Exception:
            raise BadJSON()
    raise RuntimeError("gave up after repeated network/rate errors")

def ask(user):
    for t, temp in enumerate([0, 0.3, 0.5]):
        try:
            return ask_once(user, temp)
        except BadJSON:
            print("  bad json, retry", t + 1, flush=True); time.sleep(3)
    return None

def draft_offline(cards_file, out_file, per_dimension):
    from ftcommon import read_jsonl, rubrics, write_jsonl
    cards = read_jsonl(cards_file)
    rubric_data = rubrics()
    examples = []

    if not cards:
        raise ValueError("No cards found")

    for dimension in DIMENSIONS:
        rubric = rubric_data[dimension]
        for x in range(per_dimension):
            card = cards[x % len(cards)]
            evidence_id = f"{card['id']}-chunk-0"

            evidence = [{
                "evidence_id": evidence_id,
                "card_id": card["id"],
                "quote": (card.get("text") or card.get("summary") or card["name"])[:500],
                "source": card.get("source", "unknown"),
                "url": card.get("url", ""),
            }]

            examples.append({
                "example_id": f"{card['id']}-{dimension}-{x}",
                "idea_id": card["id"],
                "idea": {
                    "title": card["name"],
                    "description": (card.get("problem") or card.get("summary") or card["name"])[:4000],
                    "source": "generated",
                },
                "dimension": dimension,
                "evidence": evidence,
                "profile": PROFILES[x % len(PROFILES)],
                "features": {},
                "rubric_version": rubric.id,
                "label": {
                    "score": 2.5,
                    "confidence": 0.3,
                    "evidence_ids": [evidence_id],
                    "reason": f"Offline heuristic draft for {card['name']} ({dimension}); requires human review.",
                },
                "label_source": "offline-heuristic",
                "checked": False,
            })

    write_jsonl(out_file, examples)
    print(f"Generated {len(examples)} offline draft examples.")
    return 0

def main(argv=None):
    global KEY

    parser = argparse.ArgumentParser()
    parser.add_argument("--cards")
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--per-dimension", type=int, default=50)
    parser.add_argument("--out")
    args = parser.parse_args(argv)

    if args.offline:
        if not args.cards or not args.out:
            parser.error("--offline requires --cards and --out")
        return draft_offline(args.cards, args.out, args.per_dimension)

    KEY = os.getenv("LLM_API_KEY")

    if not KEY:
        sys.exit("Set LLM_API_KEY first")

    ideas_file = os.getenv("IDEAS_FILE", "jobs/finetune/data/ideas.json")
    with open(ideas_file) as f:
        IDEAS = json.load(f)

    OUT = pathlib.Path(os.getenv("OUT_FILE", "jobs/finetune/data/drafts.jsonl"))
    OUT.parent.mkdir(parents=True, exist_ok=True)

    RUB = {d: load_rubric(d) for d in DIMS}

    done = set()
    if OUT.exists():
        done = {json.loads(l)["idea_id"] for l in OUT.open() if l.strip()}

    for n, idea in enumerate(IDEAS):
        if idea["id"] in done:
            continue

        profile = PROFILES[n % len(PROFILES)]
        text, ev = build_example(idea)
        evtxt = " ".join(f"[{i}] ({s}) {q}" for i, s, q in ev) or "(no evidence found)"
        core = f"IDEA: {text}\nPROFILE: {json.dumps(profile)}\nEVIDENCE: {evtxt}"
        anchors = "\n".join(f"{d}: {RUB[d][1]}" for d in DIMS)

        try:
            out = ask(core + "\nANCHORS:\n" + anchors)
        except Exception as e:
            print("stopped:", str(e)[:200], "\nProgress is saved; rerun later.")
            raise SystemExit

        if out is None:
            print("skipped idea (bad json 3x):", idea["name"][:40], flush=True)
            continue

        wrote = 0
        with OUT.open("a") as f:
            for d in DIMS:
                lab = out.get(d)

                if not isinstance(lab, dict) or not isinstance(lab.get("score"), (int, float)) or not 0 <= lab["score"] <= 5:
                    continue

                lab.setdefault("evidence_ids", [])
                f.write(json.dumps({
                    "idea_id": idea["id"],
                    "dimension": d,
                    "system": f"Score the idea on {d} using rubric {RUB[d][0]}. Reply with JSON only.",
                    "user": core,
                    "supplied_ids": [i for i, _, _ in ev],
                    "label": lab,
                    "checked": False
                }) + "\n")
                wrote += 1

        print("done", n + 1, "of", len(IDEAS), idea["name"][:40], "rows:", wrote, flush=True)
        time.sleep(24)


if __name__ == "__main__":
    main()