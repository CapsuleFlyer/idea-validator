import collections
import json
import random

random.seed(7)
cards = [json.loads(l) for l in open("services/kb/data/cards_snapshot.jsonl") if l.strip()]
cards = [c for c in cards if len(c.get("text", "")) >= 150]

seen, uniq = set(), []
for c in cards:
    k = c["name"].lower().removeprefix("show hn:").strip()
    if k not in seen:
        seen.add(k)
        uniq.append(c)

by_niche = collections.defaultdict(list)
for c in uniq:
    by_niche[(c.get("niche_tags") or ["general"])[0]].append(c)

picked = []
for _n, cs in by_niche.items():
    picked += random.sample(cs, min(len(cs), 5))   # 5 per niche, so small niches count equally
random.shuffle(picked)
picked = picked[:72]
json.dump(picked, open("jobs/finetune/data/ideas.json", "w"), indent=1)
print(len(picked), "ideas;", collections.Counter(c["source"] for c in picked))
