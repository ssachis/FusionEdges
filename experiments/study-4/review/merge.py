"""Merge Study 4's blinded reviews with the key: arms by blind review, and the frozen scorer (v11+v13+v14) vs review.

    python3 experiments/study-4/review/merge.py   (from the repo root; needs review/out1.json, out2.json)
Writes experiments/study-4/review/review-results.json.
"""
import json, collections
from math import comb
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
D = ROOT / "experiments/study-4/review"
key = json.loads((D / "key.json").read_text())
res = json.loads((ROOT / "experiments/study-4/results.json").read_text())
info = {r["run_id"]: r for r in res["runs_detail"]}
rev = []
for i in (1, 2):
    rev += json.loads((D / f"out{i}.json").read_text())
assert len(rev) == 20 and len({r["pair"] for r in rev}) == 20, "expected 20 reviewed pairs"
rows, best = [], collections.Counter()
for r in rev:
    k = key[r["pair"]]
    for lab in "ABC":
        run = info[k[f"{lab}_run"]]
        rows.append({"pair": r["pair"], "task": k["task"], "arm": k[lab], "run_id": run["run_id"],
                     "verdict": r[lab]["verdict"], "donor": r[lab]["donor_recognisable"], "host": r[lab]["host_intact"],
                     "mobile": r[lab]["mobile_ok"], "note": r[lab].get("note", ""), "strict": bool(run["strict_success"]),
                     "tokens": run["tokens"], "rounds": run["rounds_used"], "host_regression": run["host_regression"]})
    best[k[r["best"]] if r["best"] in "ABC" else r["best"]] += 1
arms = ("prompt", "loop", "loop-hidden")
A = lambda a: [x for x in rows if x["arm"] == a]


def conf(xs):
    tp = sum(x["strict"] and x["verdict"] == "works" for x in xs); fp = sum(x["strict"] and x["verdict"] != "works" for x in xs)
    fn = sum(not x["strict"] and x["verdict"] == "works" for x in xs); tn = len(xs) - tp - fp - fn; n = len(xs)
    po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {"tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None, "kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else None}


def sign(a, b, metric):
    t = collections.defaultdict(collections.Counter)
    for x in rows:
        t[x["task"]][x["arm"]] += metric(x)
    better = sum(1 for v in t.values() if v[a] > v[b]); worse = sum(1 for v in t.values() if v[b] > v[a])
    n, k = better + worse, min(better, worse)
    p = min(1.0, 2 * sum(comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0
    return {"better": better, "worse": worse, "tied": len(t) - n, "p": round(p, 4)}


pairs = (("loop", "prompt"), ("loop-hidden", "loop"), ("loop-hidden", "prompt"))
out = {
    "verdicts": {a: dict(collections.Counter(x["verdict"] for x in A(a))) for a in arms},
    "checker_pass": {a: sum(x["strict"] for x in A(a)) for a in arms},
    "review_works": {a: sum(x["verdict"] == "works" for x in A(a)) for a in arms},
    "pass_and_works": {a: sum(x["verdict"] == "works" and x["strict"] for x in A(a)) for a in arms},
    "checker_fitting_gap": {a: sum(x["strict"] for x in A(a)) - sum(x["verdict"] == "works" for x in A(a)) for a in arms},
    "tokens_per_review_works": {a: round(sum(x["tokens"] for x in A(a)) / max(1, sum(x["verdict"] == "works" for x in A(a)))) for a in arms},
    "host_not_intact_by_review": {a: sum(x["host"] != "yes" for x in A(a)) for a in arms},
    "best": dict(best),
    "sign_review_works": {f"{a} vs {b}": sign(a, b, lambda x: x["verdict"] == "works") for a, b in pairs},
    "scorer_vs_review_all": conf(rows),
    "scorer_vs_review_by_arm": {a: conf(A(a)) for a in arms},
    "loop_passes_by_round": {str(r): {"checker_pass": sum(1 for x in A("loop") if x["strict"] and x["rounds"] == r),
                                       "and_works": sum(1 for x in A("loop") if x["strict"] and x["rounds"] == r and x["verdict"] == "works")}
                             for r in sorted({x["rounds"] for x in A("loop") if x["rounds"]})},
}
fp_rows = [x for x in rows if x["strict"] and x["verdict"] != "works"]
out["false_pass_reasons"] = {"n": len(fp_rows), "donor_not_yes": sum(x["donor"] != "yes" for x in fp_rows),
                             "host_not_yes": sum(x["host"] != "yes" for x in fp_rows), "mobile_not_yes": sum(x["mobile"] != "yes" for x in fp_rows)}
(D / "review-results.json").write_text(json.dumps({**out, "rows": rows}, indent=1))
print(json.dumps(out, indent=1))
