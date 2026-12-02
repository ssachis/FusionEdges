"""Collect every quality label for benchmark results into bench/labels/labels.jsonl (no network, deterministic).

One row per (result, rater): task, split, the agent arm that produced it, run id, rater kind (ai-blind / human),
verdict (works / partly / broken / no-build) and the sub-ratings. Sources:
  experiments/study-2/review/review-results.json   Study 2, 120 results, blinded AI reviewers, 1 per pair
  experiments/study-3/review/review-results.json   Study 3, 120 results, blinded AI reviewers, 1 per packet of 3
  bench/labels/human/*.json                        people rating Study 2's human-review pairs (index.html download)

    python3 bench/make_labels.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
tasks = {json.loads(l)["id"]: json.loads(l) for l in (ROOT / "bench/tasks.jsonl").read_text().splitlines() if l.strip()}
out = []
s2 = json.loads((ROOT / "experiments/study-2/review/review-results.json").read_text())["rows"]
for r in s2:
    out.append({"task": r["task"], "split": tasks[r["task"]]["split"], "study": 2, "arm": r["arm"], "run_id": r["run_id"],
                "rater": "ai-blind", "verdict": r["verdict"], "navbar_present": r.get("navbar_present"),
                "donor_recognisable": r.get("donor_recognisable"), "host_intact": r.get("host_intact"),
                "mobile_ok": r.get("mobile_ok"), "note": r.get("note", "")})
s3 = json.loads((ROOT / "experiments/study-3/review/review-results.json").read_text())["rows"]
notes = {}
for f in sorted((ROOT / "experiments/study-3/review").glob("out*.json")):
    for r in json.loads(f.read_text()):
        for lab in "ABC":
            notes[(r["pair"], lab)] = r[lab]
key3 = json.loads((ROOT / "experiments/study-3/review/key.json").read_text())
for r in s3:
    lab = next(l for l in "ABC" if key3[r["pair"]][f"{l}_run"] == r["run_id"])
    n = notes[(r["pair"], lab)]
    out.append({"task": r["task"], "split": tasks[r["task"]]["split"], "study": 3, "arm": r["arm"], "run_id": r["run_id"],
                "rater": "ai-blind", "verdict": r["verdict"], "navbar_present": n.get("navbar_present"),
                "donor_recognisable": n.get("donor_recognisable"), "host_intact": n.get("host_intact"),
                "mobile_ok": n.get("mobile_ok"), "note": n.get("note", "")})
key2 = json.loads((ROOT / "experiments/study-2/review/key.json").read_text())
for f in sorted((ROOT / "bench/labels/human").glob("*.json")):
    for r in json.loads(f.read_text()):
        for lab in "AB":
            k = key2[r["pair"]]
            task = k["task"]
            out.append({"task": task, "split": tasks[task]["split"], "study": 2, "arm": k[lab], "run_id": k[f"{lab}_run"],
                        "rater": f"human:{f.stem}", "verdict": r[lab]["verdict"],
                        "navbar_present": r[lab].get("navbar_present"), "donor_recognisable": r[lab].get("donor_recognisable"),
                        "host_intact": r[lab].get("host_intact"), "mobile_ok": r[lab].get("mobile_ok"), "note": r[lab].get("note", "")})
(ROOT / "bench/labels/labels.jsonl").write_text("".join(json.dumps(r, sort_keys=True) + "\n" for r in out))
by = {}
for r in out:
    by[r["rater"].split(":")[0]] = by.get(r["rater"].split(":")[0], 0) + 1
print(len(out), "labels", by)
