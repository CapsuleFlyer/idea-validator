import csv
import pathlib
import sys

P = "jobs/finetune/data/check.csv"
name = sys.argv[1] if len(sys.argv) > 1 else "me"
half = sys.argv[2] if len(sys.argv) > 2 else "all"      # first | second | all
rows = list(csv.DictReader(open(P, newline="")))
fields = list(rows[0].keys())
ideas = sorted({r["idea_id"] for r in rows})
mine = set(ideas[:6]) if half == "first" else set(ideas[6:]) if half == "second" else set(ideas)

def anchors(d):
    raw = pathlib.Path(f"rubrics/{d}.yaml").read_text()
    try:
        import yaml
        a = yaml.safe_load(raw).get("anchors", {})
        return "\n".join(f"   {k}: {str(v)[:150]}" for k, v in sorted(a.items(), reverse=True))
    except Exception:
        return raw[:500]

def save():
    with open(P, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields); w.writeheader(); w.writerows(rows)

todo = [r for r in rows if r["idea_id"] in mine and not r["my_score"].strip()]
print(len(todo), "rows to do.  Enter = agree with draft | number 0-5 = your score | s = save and stop\n")
last = None
for i, r in enumerate(todo, 1):
    if r["idea_id"] != last:
        print("\n" + "=" * 90); print(r["idea_and_evidence"][:1800]); last = r["idea_id"]
    print(f"\n--- [{i}/{len(todo)}] {r['dimension'].upper()}   draft score: {r['draft_score']}")
    print("   draft reason:", r["draft_reason"][:200]); print(anchors(r["dimension"]))
    while True:
        a = input("   your score> ").strip().lower()
        if a == "s": save(); print("saved"); sys.exit()
        if a == "": a = r["draft_score"]
        try:
            v = float(a)
            if 0 <= v <= 5: break
        except ValueError: pass
        print("   enter a number 0-5, or Enter, or s")
    r["my_score"] = str(v); r["checked_by"] = name; save()
print("all done, saved")
