"""Build the labelled set with two independent labellers (Guide section 10.1).

  python eval/label_tool.py init   --who ali      # writes eval/labels_ali.jsonl (blind: no design_intent column)
  python eval/label_tool.py init   --who sara     # each person fills in "human" for every row, ALONE
  python eval/label_tool.py label  --who ali      # easiest: shows each idea and asks for g / p / n / i (saves after every answer)
  python eval/label_tool.py finish --who ali      # ONE labeller only: writes labelled_ideas.jsonl and says so honestly in labelled_by
  python eval/label_tool.py merge  eval/labels_ali.jsonl eval/labels_sara.jsonl
        -> agreement and Cohen's kappa, eval/disagreements.json, and (when every row agrees or is
           resolved) eval/labelled_ideas.jsonl with labelled_by filled in
  python eval/label_tool.py merge  A B --resolutions eval/resolutions.json   # {"C07": "PIVOT", ...} after you discuss

Allowed verdicts: GO, PIVOT, NO-GO, INSUFFICIENT_EVIDENCE. The final file is used ONLY for tuning and
measuring; never train the scoring model on it (jobs/finetune/build_dataset.py excludes these ids).
Guideline for labelling: judge the idea FOR THAT PROFILE, from what you know of the market, before you look at what the
system says. INSUFFICIENT_EVIDENCE means 'I could not find 3 independent sources on 2 platforms'.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VERDICTS = ("GO", "PIVOT", "NO-GO", "INSUFFICIENT_EVIDENCE")
HERE = Path(__file__).resolve().parent


def read(path: str | Path) -> list[dict]:
    return [json.loads(line) for line in Path(path).read_text().splitlines() if line.strip()]


def cohens_kappa(a: list[str], b: list[str]) -> float:
    """Agreement beyond chance between two labellers. 1 = identical, 0 = no better than chance."""
    n = len(a)
    if n == 0 or n != len(b):
        raise ValueError("need two equally long, non-empty label lists")
    observed = sum(x == y for x, y in zip(a, b, strict=True)) / n
    expected = sum((a.count(c) / n) * (b.count(c) / n) for c in set(a) | set(b))
    return 1.0 if expected == 1 else (observed - expected) / (1 - expected)


def validate(rows: list[dict], who: str) -> list[str]:
    errs = []
    for r in rows:
        if r.get("human") not in VERDICTS:
            errs.append(f"{who}: {r['id']} has human={r.get('human')!r}; use one of {', '.join(VERDICTS)}")
    return errs


def merge(a_rows: list[dict], b_rows: list[dict], a_name: str, b_name: str,
          resolutions: dict[str, str] | None = None) -> dict:
    resolutions = resolutions or {}
    a_by, b_by = {r["id"]: r for r in a_rows}, {r["id"]: r for r in b_rows}
    if set(a_by) != set(b_by):
        raise ValueError(f"the two files label different ideas: {sorted(set(a_by) ^ set(b_by))}")
    errs = validate(a_rows, a_name) + validate(b_rows, b_name)
    bad = [f"resolution for {i} must be one of {', '.join(VERDICTS)}" for i, v in resolutions.items() if v not in VERDICTS]
    if errs or bad:
        raise ValueError("\n".join(errs + bad))
    ids = sorted(a_by)
    la, lb = [a_by[i]["human"] for i in ids], [b_by[i]["human"] for i in ids]
    disagreements = [{"id": i, a_name: a_by[i]["human"], b_name: b_by[i]["human"], "title": a_by[i]["title"]}
                     for i in ids if a_by[i]["human"] != b_by[i]["human"]]
    unresolved = [d for d in disagreements if d["id"] not in resolutions]
    final = []
    if not unresolved:
        for i in ids:
            row = {k: v for k, v in a_by[i].items() if k not in ("design_intent",)}
            if a_by[i]["human"] == b_by[i]["human"]:
                row["human"], row["labelled_by"] = a_by[i]["human"], f"{a_name}+{b_name} (agreed)"
            else:
                row["human"], row["labelled_by"] = resolutions[i], f"{a_name}+{b_name} (resolved after discussion)"
            final.append(row)
    return {"n": len(ids), "agreement": round(sum(x == y for x, y in zip(la, lb, strict=True)) / len(ids), 3),
            "kappa": round(cohens_kappa(la, lb), 3), "disagreements": disagreements,
            "unresolved": len(unresolved), "final": final}


def cmd_init(a: argparse.Namespace) -> int:
    out = HERE / f"labels_{a.who}.jsonl"
    if out.exists() and not a.force:
        print(f"{out} exists (use --force to overwrite)", file=sys.stderr)
        return 1
    rows = [{k: v for k, v in r.items() if k != "design_intent"} | {"human": "", "labelled_by": a.who}
            for r in read(HERE / "candidates.jsonl")]
    out.write_text("".join(json.dumps(r) + "\n" for r in rows))
    print(f"wrote {out}: set \"human\" on all {len(rows)} rows, alone, then run the merge command")
    return 0


KEYS = {"g": "GO", "p": "PIVOT", "n": "NO-GO", "i": "INSUFFICIENT_EVIDENCE"}


def parse_key(answer: str) -> str | None:
    """'g' -> GO, 'p' -> PIVOT, 'n' -> NO-GO, 'i' -> INSUFFICIENT_EVIDENCE; anything else -> None. Pure; tested."""
    return KEYS.get(answer.strip().lower()[:1]) if answer.strip() else None


def cmd_label(a: argparse.Namespace) -> int:
    path = HERE / f"labels_{a.who}.jsonl"
    if not path.exists():
        print(f"{path} not found: run  python eval/label_tool.py init --who {a.who}  first", file=sys.stderr)
        return 1
    rows = read(path)
    todo = [r for r in rows if not r.get("human")]
    print(f"{len(todo)} of {len(rows)} ideas left. Answer from what you know of the market, for THIS student's profile.\n"
          "  g = GO   p = PIVOT   n = NO-GO   i = INSUFFICIENT_EVIDENCE (can't find 3 independent sources)   s = skip   q = save and quit\n")
    for r in todo:
        p = r["profile"]
        print("-" * 78)
        print(f"{r['id']}  {r['title']}  [{r.get('niche', 'no niche')}]\n{r['description']}")
        print(f"STUDENT: {p['hours_per_week']} h/week for {p['weeks_available']} weeks "
              f"= {p['hours_per_week'] * p['weeks_available']} h total, team of {p['team_size']}, goal: {p['goal']}, skills: {', '.join(p['skills'])}")
        while True:
            ans = input("verdict (g/p/n/i/s/q) > ").strip().lower()
            if ans == "q":
                print("saved. Run the same command again to continue.")
                return 0
            if ans == "s":
                break
            verdict = parse_key(ans)
            if verdict:
                r["human"] = verdict
                path.write_text("".join(json.dumps(x) + "\n" for x in rows))
                break
            print("  please type g, p, n, i, s or q")
    left = sum(1 for r in rows if not r.get("human"))
    print(f"\ndone: {len(rows) - left} labelled, {left} left." + ("" if left else " Now run the merge step."))
    return 0


def finish_single(rows: list[dict], who: str, note: str) -> list[dict]:
    """One labeller: check every row has a verdict and stamp labelled_by honestly. No kappa is possible. Pure; tested."""
    errs = validate(rows, who)
    if errs:
        raise ValueError("\n".join(errs))
    return [{k: v for k, v in r.items() if k != "design_intent"} | {"labelled_by": f"{who} ({note})"} for r in rows]


def cmd_finish(a: argparse.Namespace) -> int:
    path = HERE / f"labels_{a.who}.jsonl"
    if not path.exists():
        print(f"{path} not found", file=sys.stderr)
        return 1
    try:
        final = finish_single(read(path), a.who, a.note)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in final))
    counts = {v: sum(r["human"] == v for r in final) for v in VERDICTS}
    print(f"wrote {a.out}: {counts}\nSingle labeller: there is NO kappa. Say so in the report (known limits) and in docs/AI-USAGE.md.")
    return 0


def cmd_merge(a: argparse.Namespace) -> int:
    ra, rb = read(a.a), read(a.b)
    names = [Path(p).stem.removeprefix("labels_") for p in (a.a, a.b)]
    res = json.loads(Path(a.resolutions).read_text()) if a.resolutions else {}
    try:
        m = merge(ra, rb, names[0], names[1], res)
    except ValueError as exc:
        print(exc, file=sys.stderr)
        return 1
    print(f"{m['n']} ideas, raw agreement {m['agreement']}, Cohen's kappa {m['kappa']}")
    (HERE / "disagreements.json").write_text(json.dumps(m["disagreements"], indent=2))
    if m["unresolved"]:
        print(f"{m['unresolved']} disagreement(s) to discuss: see eval/disagreements.json, then write eval/resolutions.json "
              "as {\"C07\": \"PIVOT\"} and rerun with --resolutions")
        return 2
    Path(a.out).write_text("".join(json.dumps(r) + "\n" for r in m["final"]))
    counts = {v: sum(r["human"] == v for r in m["final"]) for v in VERDICTS}
    print(f"wrote {a.out}: {counts}. Report the kappa and the disagreement count in the report.")
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    i = sub.add_parser("init")
    i.add_argument("--who", required=True)
    i.add_argument("--force", action="store_true")
    i.set_defaults(fn=cmd_init)
    lb = sub.add_parser("label")
    lb.add_argument("--who", required=True)
    lb.set_defaults(fn=cmd_label)
    f = sub.add_parser("finish")
    f.add_argument("--who", required=True)
    f.add_argument("--note", default="single labeller, reviewed AI-suggested labels")
    f.add_argument("--out", default=str(HERE / "labelled_ideas.jsonl"))
    f.set_defaults(fn=cmd_finish)
    m = sub.add_parser("merge")
    m.add_argument("a")
    m.add_argument("b")
    m.add_argument("--resolutions", default="")
    m.add_argument("--out", default=str(HERE / "labelled_ideas.jsonl"))
    m.set_defaults(fn=cmd_merge)
    a = ap.parse_args(argv)
    return a.fn(a)


if __name__ == "__main__":
    raise SystemExit(main())
