"""Several people rated the same blinded pairs: how much do they agree with each other, with the AI reviewers, and
with the checker? (no AI calls)

    python3 experiments/study-2/review/human/agreement_multi.py sachi.json teammate1.json teammate2.json

Each file is a human-ratings.json downloaded from index.html (rename them so they don't overwrite each other).
Reports: Fleiss' kappa between people on the verdict (works / partly / broken / no-build) and on "works or not";
the people's majority verdict per result; how often the checker's pass and the AI reviewers' verdict match it.
"""
import json, sys
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
files = [Path(a) for a in sys.argv[1:]]
if len(files) < 2:
    sys.exit("Give at least 2 rating files.")
raters = [{r["pair"]: r for r in json.loads(f.read_text())} for f in files]
pairs = sorted(set.intersection(*(set(r) for r in raters)))
ai = {}
for f in sorted(HERE.parent.glob("out*.json")):
    ai.update({r["pair"]: r for r in json.loads(f.read_text())})
key = json.loads((HERE.parent / "key.json").read_text())
strict = {r["run_id"]: r["strict_success"] for r in json.loads((HERE.parent.parent / "results.json").read_text())["runs_detail"]}


def fleiss(items, cats):
    """items: list of label lists (one label per rater)."""
    n = len(items[0]); N = len(items)
    p_j = {c: sum(it.count(c) for it in items) / (N * n) for c in cats}
    P_i = [(sum(it.count(c) ** 2 for c in cats) - n) / (n * (n - 1)) for it in items]
    Pbar, Pe = sum(P_i) / N, sum(v * v for v in p_j.values())
    return (Pbar - Pe) / (1 - Pe) if Pe < 1 else 1.0


items, works_items, rows = [], [], []
for p in pairs:
    for lab in "AB":
        labels = [r[p][lab]["verdict"] for r in raters]
        items.append(labels)
        works_items.append(["works" if x == "works" else "not" for x in labels])
        maj, cnt = Counter(labels).most_common(1)[0]
        run = key[p][f"{lab}_run"]
        rows.append({"pair": p, "lab": lab, "arm": key[p][lab], "people": labels, "majority": maj if cnt * 2 > len(labels) else "split",
                     "checker_pass": bool(strict.get(run)), "ai": ai.get(p, {}).get(lab, {}).get("verdict")})

print(f"{len(raters)} raters, {len(pairs)} pairs, {len(items)} results\n")
print(f"{'pair':5} {'res':3} {'arm':11} {'checker':8} {'AI':9} people -> majority")
for r in rows:
    print(f"{r['pair']:5} {r['lab']:3} {r['arm']:11} {'pass' if r['checker_pass'] else 'fail':8} {str(r['ai']):9} "
          f"{', '.join(r['people'])} -> {r['majority']}")
print(f"\nFleiss' kappa, 4-way verdict: {fleiss(items, ['works', 'partly', 'broken', 'no-build']):.2f}")
print(f"Fleiss' kappa, works vs not:  {fleiss(works_items, ['works', 'not']):.2f}")
decided = [r for r in rows if r["majority"] != "split"]
ck = sum((r["majority"] == "works") == r["checker_pass"] for r in decided)
ak = sum((r["majority"] == "works") == (r["ai"] == "works") for r in decided if r["ai"])
print(f"Checker pass == people's 'works': {ck}/{len(decided)}")
print(f"AI reviewers' 'works' == people's 'works': {ak}/{sum(1 for r in decided if r['ai'])}")
print("\nRule of thumb (Landis & Koch): kappa 0.41-0.60 moderate, 0.61-0.80 substantial. If people agree with each other "
      "much more than with the checker, the checker, not the raters, is what needs fixing.")
