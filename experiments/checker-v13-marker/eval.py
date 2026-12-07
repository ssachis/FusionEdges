"""Candidate v13 (marker visibility): re-run the frozen contract check on the built sites of Studies 2 and 3, with and
without FUSIONEDGES_MARKER_DESCENDANTS, and compare each against the blind review labels.

    python3 experiments/checker-v13-marker/eval.py        (from the repo root, on the Mac: needs Playwright)
Writes experiments/checker-v13-marker/v13-eval.json. No AI, no tokens.
"""
import json, os, sys, collections
from pathlib import Path
REPO = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPO))
from fusionedges import browser  # noqa: E402

OUT = Path(__file__).with_name("v13-eval.json")
CACHE = Path(__file__).with_name("probe-cache.json")
cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}


def site(run_id):
    for d in ("dist", "build", "out"):
        if (REPO / "output" / run_id / "project" / d / "index.html").exists():
            return REPO / "output" / run_id / "project" / d


def contract_problems(run_id, contract, flag):
    key = f"{run_id}|{flag}"
    if key not in cache:
        os.environ["FUSIONEDGES_MARKER_DESCENDANTS"] = "1" if flag else "0"
        root = site(run_id)
        r = browser.inspect(root, "navbar", wait_ms=1500, contract=contract) if root else None
        cache[key] = None if not r or r.get("skipped") else \
            sorted({p for v in r.get("viewports", {}).values() for p in v.get("contract_problems", [])})
        CACHE.write_text(json.dumps(cache))
    return cache[key]


rows = []
for study in ("study-2", "study-3"):
    S = REPO / "experiments" / study
    v11 = {r["run_id"]: r for r in json.loads((S / "checker-v11/v11-eval.json").read_text())["rows"]}
    rec = {r["run_id"]: r for r in json.loads((S / "results.json").read_text())["runs_detail"]}
    for rid, r in v11.items():
        if r["v10"]:                       # already passes v11: the candidate can only add passes
            rows.append({**r, "study": study, "v13": True, "changed": False}); continue
        run = json.loads((REPO / "output" / rid / "run.json").read_text())
        contract = (run.get("params") or run).get("acceptance")
        probs = (run.get("browser") or {}).get("problems") or []
        only_marker = (run.get("build") or {}).get("ok") and probs and all("unexpected visibility: [data-fe-transfer" in p for p in probs)
        other_fail = [k for k, c in ((run.get("checks") or {}).get("checks") or {}).items() if c.get("pass") is False and k != "browser"]
        v13 = False
        if only_marker and not other_fail and not r["unstyled"] and contract:
            before, after = contract_problems(rid, contract, False), contract_problems(rid, contract, True)
            v13 = after == [] and before != []
        rows.append({**r, "study": study, "v13": v13, "changed": v13})


def conf(key, xs):
    tp = sum(x[key] and x["review"] == "works" for x in xs); fp = sum(x[key] and x["review"] != "works" for x in xs)
    fn = sum(not x[key] and x["review"] == "works" for x in xs); tn = len(xs) - tp - fp - fn; n = len(xs)
    po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {"passes": tp + fp, "tp": tp, "fp": fp, "fn": fn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None, "kappa": round((po - pe) / (1 - pe), 3)}


out = {s: {"v11": conf("v10", [x for x in rows if x["study"] == s]), "v13": conf("v13", [x for x in rows if x["study"] == s]),
           "new_passes_by_review": collections.Counter(x["review"] for x in rows if x["study"] == s and x["changed"])}
       for s in ("study-2", "study-3")}
OUT.write_text(json.dumps({**out, "rows": rows}, indent=1, default=dict))
print(json.dumps(out, indent=1, default=dict))
