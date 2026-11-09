"""Unblind the Study 1 review: join reviewer ratings (out*.json) to the key, summarise per arm and per task."""
import collections, json, math, sys
from pathlib import Path

key = json.loads(Path(sys.argv[1]).read_text())
ratings = []
for f in sorted(Path(sys.argv[2]).glob("out*.json")):
    ratings += json.loads(f.read_text())
seen = {r["pair"] for r in ratings}
missing = sorted(set(key) - seen)
rows = []
for r in ratings:
    k = key[r["pair"]]
    for lab in "AB":
        rows.append({"pair": r["pair"], "task": k["task"], "repeat": k["repeat"], "arm": k[lab], "run_id": k[f"{lab}_run"],
                     **{f: r[lab].get(f) for f in ("navbar_present", "donor_recognisable", "host_intact", "mobile_ok", "verdict", "note")}})
    r["better_arm"] = {"A": k["A"], "B": k["B"]}.get(r["better"], r["better"])

name = {"prompt": "Agent alone", "adaptive": "FusionEdges"}
out = {"pairs_rated": len(ratings), "missing_pairs": missing, "arms": {}, "better": {}, "per_task": {}}
for arm in ("prompt", "adaptive"):
    xs = [x for x in rows if x["arm"] == arm]
    out["arms"][arm] = {f: dict(collections.Counter(x[f] for x in xs)) for f in ("verdict", "donor_recognisable", "host_intact", "mobile_ok")}
out["better"] = dict(collections.Counter(r["better_arm"] for r in ratings))

# per task (each task once): share of 'works' verdicts per arm, then a sign test, like the primary analysis
share = collections.defaultdict(lambda: collections.defaultdict(list))
for x in rows:
    share[x["task"]][x["arm"]].append(x["verdict"] == "works")
fe = ag = 0
for t, d in share.items():
    a, f = sum(d["prompt"]) / len(d["prompt"]), sum(d["adaptive"]) / len(d["adaptive"])
    out["per_task"][t] = {"prompt": a, "adaptive": f}
    fe += f > a; ag += f < a
n, k = fe + ag, min(fe, ag)
out["per_task_review_works"] = {"fusionedges_better": fe, "agent_better": ag, "tied": len(share) - n,
                                "sign_test_p": min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n) if n else 1.0}
out["rows"], out["pairs"] = rows, ratings
Path(sys.argv[3]).write_text(json.dumps(out, indent=1))

print(f"pairs rated {len(ratings)}/60, missing {missing}")
for f in ("verdict", "donor_recognisable", "host_intact", "mobile_ok"):
    print(f"\n{f}")
    for arm in ("prompt", "adaptive"):
        print(f"  {name[arm]:12} {out['arms'][arm][f]}")
print("\nwhich is better (per pair):", {name.get(k, k): v for k, v in out["better"].items()})
p = out["per_task_review_works"]
print(f"per task ('works' share): FusionEdges better {p['fusionedges_better']}, agent better {p['agent_better']}, tied {p['tied']}, p={p['sign_test_p']:.3f}")
