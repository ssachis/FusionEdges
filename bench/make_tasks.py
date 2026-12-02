"""Build bench/tasks.jsonl from the frozen study specs (no network, deterministic).

dev  = the 30 tasks of Studies 1 and 2 (FusionEdges' methods were designed while looking at these)
test = the 20 fresh tasks of Study 3 (chosen by a recorded rule after Nov 6, 2026; never used to design anything
       before Study 3. Checker v10 was developed after seeing Study 3's review, so its scorer was not blind to them.)

    python3 bench/make_tasks.py
"""
import hashlib, json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = [("dev", "experiments/study-2-final.json", "Studies 1-2"), ("test", "experiments/study-3-fresh.json", "Study 3")]
rows, seen = [], set()
for split, spec, origin in SRC:
    for t in json.loads((ROOT / spec).read_text())["tasks"]:
        assert t["id"] not in seen, t["id"]
        seen.add(t["id"])
        rows.append({"id": t["id"], "split": split, "origin": origin, "component": "navbar",
                     "host": t["source"], "donor": t["donor"], "host_build": t["host_build"],
                     "host_nav_file": t["host_nav_file"], "donor_component_file": t["donor_component_file"],
                     "donor_file_sha256": t["donor_file_sha256"], "prompt": t["prompt"], "acceptance": t["acceptance"]})
text = "".join(json.dumps(r, sort_keys=True) + "\n" for r in rows)
(ROOT / "bench/tasks.jsonl").write_text(text)
(ROOT / "bench/tasks.sha256").write_text(hashlib.sha256(text.encode()).hexdigest() + "  tasks.jsonl\n")
print(len(rows), "tasks:", sum(r["split"] == "dev" for r in rows), "dev,", sum(r["split"] == "test" for r in rows), "test")
