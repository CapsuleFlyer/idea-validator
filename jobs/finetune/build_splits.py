import csv
import glob
import json
import random

random.seed(3)
D = "jobs/finetune/data/"
rows = [json.loads(l) for f in glob.glob(D + "drafts_*.jsonl") for l in open(f) if l.strip()]
test_ids = set(json.load(open(D + "test_ids.json")))
human = {(r["idea_id"], r["dimension"]): float(r["my_score"])
         for r in csv.DictReader(open(D + "check.csv")) if r["my_score"].strip()}

def msg(r, lab):
    out = {"score": lab["score"], "confidence": lab.get("confidence", 0.5),
           "evidence_ids": lab.get("evidence_ids", []), "reason": lab.get("reason", "")}
    return {"messages": [{"role": "system", "content": r["system"]},
                         {"role": "user", "content": r["user"]},
                         {"role": "assistant", "content": json.dumps(out)}]}

test, meta, trainval = [], [], []
for r in rows:
    lab = r["label"]
    if r["idea_id"] in test_ids:
        h = human.get((r["idea_id"], r["dimension"]))
        if h is None: continue
        test.append(msg(r, dict(lab, score=h)))
        meta.append({"idea_id": r["idea_id"], "dimension": r["dimension"], "human": h,
                     "hosted_draft": lab["score"], "supplied_ids": r["supplied_ids"]})
    elif set(lab.get("evidence_ids", [])) <= set(r["supplied_ids"]):
        trainval.append((r["idea_id"], msg(r, lab)))

ids = sorted({i for i, _ in trainval}); random.shuffle(ids)
val_ids = set(ids[:max(2, len(ids) // 10)])
dump = lambda p, xs: open(D + p, "w").write("\n".join(json.dumps(x) for x in xs) + "\n")
dump("train.jsonl", [m for i, m in trainval if i not in val_ids])
dump("val.jsonl", [m for i, m in trainval if i in val_ids])
dump("test.jsonl", test); dump("test_meta.jsonl", meta)
print("train", sum(1 for i, _ in trainval if i not in val_ids), "| val", sum(1 for i, _ in trainval if i in val_ids), "| test", len(test))
