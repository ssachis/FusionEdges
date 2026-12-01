"""Read-only: score Study 2's finished runs with the CURRENT static checks (v9) and compare with the blinded review.
Nothing in output/ or the database is changed. The browser check is kept from run time (v9's contrast check needs a
browser re-run, so it is not included here).

    python3 experiments/study2_rescore_v9.py   -> experiments/study-2/rescore-v9.json
"""
import json, shutil, sys, tempfile
from pathlib import Path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fusionedges import diffs, paths
from fusionedges.checks import CHECKS_VERSION, component_checks
from fusionedges.rescore import _export

res = json.loads((ROOT / "experiments/study-2/results.json").read_text())
rev = json.loads((ROOT / "experiments/study-2/review/review-results.json").read_text())
verdict = {r["run_id"]: r["verdict"] for r in rev["rows"]}
out = []
for r in res["runs_detail"]:
    rec = json.loads((paths.OUTPUT / r["run_id"] / "run.json").read_text())
    comp = (rec.get("options") or {}).get("component")
    tmp = Path(tempfile.mkdtemp(prefix="fe-v9-"))
    try:
        base, donor = tmp / "base", tmp / "donor"; base.mkdir(); donor.mkdir()
        diffs._baseline(rec, paths.OUTPUT / r["run_id"] / "project", base)
        new = component_checks(base, paths.OUTPUT / r["run_id"] / "project", comp, rec.get("build") or {},
                               rec.get("source_framework") or "", donor=_export(rec.get("donor") or {}, donor),
                               facts=rec.get("facts") or [])
        app = [v.get("pass") for v in new["checks"].values() if v.get("pass") is not None]
        static_ok = bool(app) and all(x is True for x in app)
        newly = sorted(k for k, v in new["checks"].items() if v.get("pass") is False
                       and ((rec.get("checks") or {}).get("checks") or {}).get(k, {}).get("pass") is not False)
        v9 = bool(r["strict_success"]) and static_ok    # v9 can only take passes away (browser part unchanged)
        out.append({"run_id": r["run_id"], "arm": r["arm"], "task": r["task_id"], "v5": r["strict_success"], "v9": v9,
                    "newly_failing": newly, "review": verdict.get(r["run_id"])})
    except Exception as e:     # noqa: BLE001
        out.append({"run_id": r["run_id"], "arm": r["arm"], "v5": r["strict_success"], "v9": None, "error": str(e)[:200],
                    "review": verdict.get(r["run_id"])})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

def conf(key):
    rows = [x for x in out if x.get(key) is not None and x["review"]]
    tp = sum(1 for x in rows if x[key] and x["review"] == "works"); fp = sum(1 for x in rows if x[key] and x["review"] != "works")
    fn = sum(1 for x in rows if not x[key] and x["review"] == "works"); tn = len(rows) - tp - fp - fn
    n = len(rows); po = (tp + tn) / n; pe = ((tp + fp) * (tp + fn) + (fn + tn) * (fp + tn)) / n ** 2
    return {"n": n, "tp": tp, "fp": fp, "fn": fn, "tn": tn, "precision": round(tp / (tp + fp), 3) if tp + fp else None,
            "recall": round(tp / (tp + fn), 3) if tp + fn else None, "kappa": round((po - pe) / (1 - pe), 3)}
summary = {"checks_version": CHECKS_VERSION, "errors": sum(1 for x in out if x.get("error")),
           "v5_vs_review": conf("v5"), "v9_vs_review": conf("v9"),
           "by_arm": {a: {"v5": sum(x["v5"] for x in out if x["arm"] == a), "v9": sum(bool(x["v9"]) for x in out if x["arm"] == a)}
                      for a in ("prompt", "loop")},
           "lost_passes": [{k: x[k] for k in ("run_id", "arm", "newly_failing", "review")} for x in out if x["v5"] and x["v9"] is False]}
(ROOT / "experiments/study-2/rescore-v9.json").write_text(json.dumps({"summary": summary, "runs": out}, indent=1))
print(json.dumps(summary, indent=1))
