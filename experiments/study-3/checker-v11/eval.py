"""Re-run the browser check (v10 styling probe) on Study 3's built sites; compare checker v9 vs v10 with the blind review.

    python3 eval_v10.py <sites dir> <study-3 dir (results.json, review/review-results.json)> <fusionedges repo>
"""
import json, sys, collections
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SITES, S3, REPO = map(Path, sys.argv[1:4])
sys.path.insert(0, str(REPO))
from fusionedges import browser  # noqa: E402

res = json.loads((S3 / "results.json").read_text())["runs_detail"]
rev = {r["run_id"]: r for r in json.loads((S3 / "review/review-results.json").read_text())["rows"]}
cache = Path("v10-probe.json")
probes = json.loads(cache.read_text()) if cache.exists() else {}


def probe(run_id):
    for d in ("dist", "build", "out"):
        root = SITES / run_id / "project" / d
        if (root / "index.html").exists():
            r = browser.inspect(root, "navbar", wait_ms=1500)
            return run_id, r
    return run_id, None


todo = [r["run_id"] for r in res if r["run_id"] not in probes]
with ThreadPoolExecutor(4) as ex:
    for i, (rid, r) in enumerate(ex.map(probe, todo)):
        probes[rid] = r
        if i % 10 == 0:
            cache.write_text(json.dumps(probes))
cache.write_text(json.dumps(probes))

rows = []
for r in res:
    p = probes.get(r["run_id"])
    unstyled = [x for x in browser.problems(p, None, "navbar") if "is unstyled" in x or "wrong layout" in x] if p and not p.get("skipped") else []
    v = rev[r["run_id"]]
    rows.append({"run_id": r["run_id"], "arm": r["arm"], "task": r["task_id"], "v9": bool(r["strict_success"]),
                 "v10": bool(r["strict_success"]) and not unstyled, "unstyled": unstyled, "review": v["verdict"],
                 "probe_skipped": bool(p and p.get("skipped")), "no_site": p is None})


def conf(key, arm=None):
    xs = [x for x in rows if arm is None or x["arm"] == arm]
    tp = sum(x[key] and x["review"] == "works" for x in xs); fp = sum(x[key] and x["review"] != "works" for x in xs)
    fn = sum(not x[key] and x["review"] == "works" for x in xs); tn = len(xs) - tp - fp - fn
    n = len(xs); po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {"passes": tp + fp, "tp": tp, "fp": fp, "fn": fn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None, "kappa": round((po - pe) / (1 - pe), 3) if pe < 1 else None}


out = {"v9": conf("v9"), "v10": conf("v10"),
       "by_arm": {a: {"v9": conf("v9", a), "v10": conf("v10", a)} for a in sorted({x["arm"] for x in rows})},
       "removed_passes": collections.Counter(x["review"] for x in rows if x["v9"] and not x["v10"]),
       "flagged_any_run": sum(1 for x in rows if x["unstyled"]),
       "flagged_by_review": collections.Counter(x["review"] for x in rows if x["unstyled"]),
       "probe_skipped": sum(x["probe_skipped"] for x in rows), "no_site": sum(x["no_site"] for x in rows)}
Path("v10-eval.json").write_text(json.dumps({**out, "rows": rows}, indent=1, default=dict))
print(json.dumps(out, indent=1, default=dict))
