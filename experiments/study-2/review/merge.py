"""Unblind the Study 2 visual review: join ratings (out*.json) to key.json, summarise per arm and per task, and
measure how often the automatic strict_success agrees with the reviewer's visual verdict.

    python3 experiments/study-2/review/merge.py   -> experiments/study-2/review/review-results.json
"""
import collections, json, math
from pathlib import Path

HERE = Path(__file__).resolve().parent
key = json.loads((HERE / "key.json").read_text())
res = json.loads((HERE.parent / "results.json").read_text())
strict = {r["run_id"]: r["strict_success"] for r in res["runs_detail"]}
ratings = []
for f in sorted(HERE.glob("out*.json")):
    ratings += json.loads(f.read_text())
missing = sorted(set(key) - {r["pair"] for r in ratings})
F = ("navbar_present", "donor_recognisable", "host_intact", "mobile_ok", "verdict")
rows = []
for r in ratings:
    k = key[r["pair"]]
    for lab in "AB":
        rows.append({"pair": r["pair"], "task": k["task"], "repeat": k["repeat"], "arm": k[lab], "run_id": k[f"{lab}_run"],
                     "strict_success": strict.get(k[f"{lab}_run"]), **{f: r[lab].get(f) for f in F}, "note": r[lab].get("note")})
    r["better_arm"] = {"A": k["A"], "B": k["B"]}.get(r["better"], r["better"])

def sign(w, l):
    n, k = w + l, min(w, l)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0

out = {"pairs_rated": len(ratings), "missing_pairs": missing, "rater": "blinded AI reviewers (4 batches of 15 pairs)",
       "arms": {}, "better": dict(collections.Counter(r["better_arm"] for r in ratings))}
for arm in ("prompt", "loop"):
    xs = [x for x in rows if x["arm"] == arm]
    out["arms"][arm] = {f: dict(collections.Counter(x[f] for x in xs)) for f in F}
    out["arms"][arm]["works_and_donor_yes"] = sum(1 for x in xs if x["verdict"] == "works" and x["donor_recognisable"] == "yes")
# per task (each task once), reviewer 'works' share
share = collections.defaultdict(lambda: collections.defaultdict(list))
for x in rows:
    share[x["task"]][x["arm"]].append(x["verdict"] == "works")
w = sum(1 for d in share.values() if sum(d["loop"]) / len(d["loop"]) > sum(d["prompt"]) / len(d["prompt"]))
l = sum(1 for d in share.values() if sum(d["loop"]) / len(d["loop"]) < sum(d["prompt"]) / len(d["prompt"]))
out["per_task_review_works"] = {"loop_better": w, "agent_better": l, "tied": len(share) - w - l, "sign_test_p": sign(w, l)}
# checker vs eyes
agree = collections.Counter((bool(x["strict_success"]), x["verdict"], x["donor_recognisable"]) for x in rows)
passed = [x for x in rows if x["strict_success"]]
out["checker_vs_review"] = {
    "strict_pass_runs": len(passed),
    "of_which_review_works": sum(1 for x in passed if x["verdict"] == "works"),
    "of_which_donor_recognisable_yes": sum(1 for x in passed if x["donor_recognisable"] == "yes"),
    "of_which_donor_recognisable_no": sum(1 for x in passed if x["donor_recognisable"] == "no"),
    "strict_fail_but_review_works": sum(1 for x in rows if not x["strict_success"] and x["verdict"] == "works"),
    "by_arm": {arm: {"strict_pass": sum(1 for x in passed if x["arm"] == arm),
                     "pass_and_looks_like_donor": sum(1 for x in passed if x["arm"] == arm and x["verdict"] == "works"
                                                      and x["donor_recognisable"] == "yes")} for arm in ("prompt", "loop")}}
out["rows"], out["pairs"] = rows, ratings
(HERE / "review-results.json").write_text(json.dumps(out, indent=1))
print(json.dumps({k: v for k, v in out.items() if k not in ("rows", "pairs")}, indent=1))
