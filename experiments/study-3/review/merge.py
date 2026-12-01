"""Merge Study 3's blinded reviews with the key; compare arms by eye and the checker against the review."""
import json, sys, collections
from math import comb
from pathlib import Path

D = Path(sys.argv[1]); U = Path(sys.argv[2])
key = json.loads((U / "review/key.json").read_text())
res = json.loads((U / "results.json").read_text())
strict = {r["run_id"]: r["strict_success"] for r in res["runs_detail"]}
rev = []
for i in range(1, 5):
    rev += json.loads((D / f"out{i}.json").read_text())
assert len(rev) == 40 and len({r["pair"] for r in rev}) == 40
rows, best = [], collections.Counter()
for r in rev:
    k = key[r["pair"]]
    for lab in "ABC":
        rows.append({"pair": r["pair"], "task": k["task"], "repeat": k["repeat"], "arm": k[lab], "run_id": k[f"{lab}_run"],
                     "verdict": r[lab]["verdict"], "donor": r[lab]["donor_recognisable"], "host": r[lab]["host_intact"],
                     "mobile": r[lab]["mobile_ok"], "strict": bool(strict[k[f"{lab}_run"]])})
    best[k[r["best"]] if r["best"] in "ABC" else r["best"]] += 1
arms = ("prompt", "loop", "loop-fresh")
out = {"verdicts": {a: dict(collections.Counter(x["verdict"] for x in rows if x["arm"] == a)) for a in arms},
       "works": {a: sum(x["verdict"] == "works" for x in rows if x["arm"] == a) for a in arms},
       "works_and_strict": {a: sum(x["verdict"] == "works" and x["strict"] for x in rows if x["arm"] == a) for a in arms},
       "donor_yes": {a: sum(x["donor"] == "yes" for x in rows if x["arm"] == a) for a in arms},
       "best": dict(best)}
def sign(a, b, metric):
    t = collections.defaultdict(lambda: collections.Counter())
    for x in rows:
        t[x["task"]][x["arm"]] += metric(x)
    better = sum(1 for v in t.values() if v[a] > v[b]); worse = sum(1 for v in t.values() if v[b] > v[a])
    n, k = better + worse, min(better, worse)
    p = min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    return {"better": better, "worse": worse, "tied": len(t) - n, "p": round(p, 4)}
out["sign_review_works"] = {f"{a} vs {b}": sign(a, b, lambda x: x["verdict"] == "works")
                            for a, b in (("loop", "prompt"), ("loop-fresh", "loop"), ("loop-fresh", "prompt"))}
out["sign_works_and_strict"] = {f"{a} vs {b}": sign(a, b, lambda x: x["verdict"] == "works" and x["strict"])
                                for a, b in (("loop", "prompt"), ("loop-fresh", "loop"), ("loop-fresh", "prompt"))}
tp = sum(1 for x in rows if x["strict"] and x["verdict"] == "works"); fp = sum(1 for x in rows if x["strict"] and x["verdict"] != "works")
fn = sum(1 for x in rows if not x["strict"] and x["verdict"] == "works"); tn = len(rows) - tp - fp - fn
n = len(rows); po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
out["checker_v9_vs_review"] = {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(tp / (tp + fp), 3),
                               "recall": round(tp / (tp + fn), 3), "kappa": round((po - pe) / (1 - pe), 3)}
fp_rows = [x for x in rows if x["strict"] and x["verdict"] != "works"]
out["false_pass_reasons"] = {"donor_not_yes": sum(x["donor"] != "yes" for x in fp_rows), "host_not_yes": sum(x["host"] != "yes" for x in fp_rows),
                             "mobile_not_yes": sum(x["mobile"] != "yes" for x in fp_rows), "n": len(fp_rows)}
(D / "review-results.json").write_text(json.dumps({**out, "rows": rows}, indent=1))
print(json.dumps(out, indent=1))
