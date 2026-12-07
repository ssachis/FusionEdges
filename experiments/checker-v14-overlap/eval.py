"""Candidate v14 (fixed navbar covers host text), on top of v13. Re-checks every result that passes v13 in Studies 2
and 3 with FUSIONEDGES_OVERLAP_CHECK=1 and compares with the blind review labels. No AI, no tokens.

    python3 experiments/checker-v14-overlap/eval.py        (repo root, on the Mac: needs Playwright)
Reads experiments/checker-v13-marker/v13-eval.json; writes experiments/checker-v14-overlap/v14-eval.json.
"""
import json, os, sys, collections
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from fusionedges import browser  # noqa: E402

HERE = Path(__file__).parent
OUT, CACHE = HERE / "v14-eval.json", HERE / "probe-cache.json"
cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
os.environ["FUSIONEDGES_MARKER_DESCENDANTS"] = "1"
os.environ["FUSIONEDGES_OVERLAP_CHECK"] = "1"


def site(rid):
    for d in ("dist", "build", "out"):
        if (REPO / "output" / rid / "project" / d / "index.html").exists():
            return REPO / "output" / rid / "project" / d


def covered(rid):
    if rid not in cache:
        run = json.loads((REPO / "output" / rid / "run.json").read_text())
        contract = (run.get("params") or run).get("acceptance")
        root = site(rid)
        r = browser.inspect(root, "navbar", wait_ms=1500, contract=contract) if root and contract else None
        if not r or r.get("skipped"):
            sys.exit(f"browser check skipped for {rid}: {r and r.get('reason')}  (delete {CACHE.name} after fixing)")
        cache[rid] = {vp: [p for p in v.get("contract_problems", []) if "covered by component" in p or "overlap check" in p]
                      for vp, v in r.get("viewports", {}).items()}
        CACHE.write_text(json.dumps(cache, indent=1))
    return cache[rid]


rows = json.loads((REPO / "experiments/checker-v13-marker/v13-eval.json").read_text())["rows"]
for i, x in enumerate(rows):
    x["v13pass"] = bool(x["v10"] or x["v13"])
    x["overlap"] = covered(x["run_id"]) if x["v13pass"] else None
    x["v14"] = x["v13pass"] and not any(x["overlap"].values())
    print(f"{i+1}/{len(rows)} {x['run_id']} review={x['review']} v14={x['v14']}", flush=True) if x["v13pass"] else None


def conf(key, xs):
    tp = sum(x[key] and x["review"] == "works" for x in xs); fp = sum(x[key] and x["review"] != "works" for x in xs)
    fn = sum(not x[key] and x["review"] == "works" for x in xs); tn = len(xs) - tp - fp - fn; n = len(xs)
    po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {"passes": tp + fp, "tp": tp, "fp": fp, "fn": fn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None, "kappa": round((po - pe) / (1 - pe), 3)}


out = {s: {"v11": conf("v10", [x for x in rows if x["study"] == s]),
           "v13": conf("v13pass", [x for x in rows if x["study"] == s]),
           "v14": conf("v14", [x for x in rows if x["study"] == s]),
           "removed_by_v14": collections.Counter(x["review"] for x in rows if x["study"] == s and x["v13pass"] and not x["v14"])}
       for s in ("study-2", "study-3")}
OUT.write_text(json.dumps({**out, "rows": rows}, indent=1, default=dict))
print(json.dumps(out, indent=1, default=dict))
