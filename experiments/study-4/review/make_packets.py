"""Blinded Study 4 visual-review packets, same format as Study 3 (experiments/study-4/review), 3 results per task.

One packet per (task, repeat): the agent-alone, loop and loop-hidden runs, randomly labelled A/B/C (seed 261207), screenshots
at 1280px and 390px (+ the navbar crop when the contract found it), the donor navbar's source, and the host texts that
must survive. The key (which label is which arm) is written to key.json and never put in a packet.
"""
import json, random, zipfile
from pathlib import Path
from PIL import Image

ROOT = Path(__file__).resolve().parents[3]
spec = json.loads((ROOT / "experiments/study-4-fresh.json").read_text())
res = json.loads((ROOT / "experiments/study-4/results.json").read_text())
OUT = ROOT / "experiments/study-4/review/packet"
OUT.mkdir(parents=True, exist_ok=True)
rng = random.Random(261207)
by = {}
for r in res["runs_detail"]:
    by.setdefault((r["task"], r["repeat"]), {})[r["arm"]] = r
key = {}
def repo_dir(url):
    repo, commit = url.split("github.com/")[1].split("/tree/")
    owner, name = repo.split("/")[:2]
    return ROOT / "examples" / f"{owner}__{name}" / commit.split("/")[0]   # repos are cached per pinned commit
n = 0
for (t, rep) in sorted(by):
    n += 1
    pid = f"P{n:02d}"
    arms = ["prompt", "loop", "loop-hidden"]
    rng.shuffle(arms)
    task = spec["tasks"][t - 1]
    d = OUT / pid
    d.mkdir(exist_ok=True)
    info = {"pair": pid, "donor_navbar_file": task.get("donor_component_file"),
            "host_texts_that_must_survive": [], "results": {}}
    acc = task.get("acceptance") or {}
    for k in ("preserved", "host_texts", "preserve"):
        for p in acc.get(k, []) or []:
            info["host_texts_that_must_survive"].append(p.get("text") if isinstance(p, dict) else str(p))
    src = repo_dir(task["donor"]) / (task.get("donor_component_file") or "")
    (d / "donor-navbar-source.txt").write_text(src.read_text()[:12000] if src.is_file() else "(donor file not found)")
    key[pid] = {"task": task["id"], "repeat": rep}
    for lab, arm in zip("ABC", arms):
        r = by[(t, rep)][arm]
        key[pid][lab], key[pid][f"{lab}_run"] = arm, r["run_id"]
        b = ROOT / "output" / r["run_id"] / "browser"
        shots = []
        for name in ("desktop", "mobile", "desktop-component", "mobile-component"):
            f = b / f"{name}.png"
            if f.is_file():
                im = Image.open(f).convert("RGB")
                if im.width > 1000:
                    im = im.resize((1000, round(im.height * 1000 / im.width)))
                im.save(d / f"{lab}-{name}.jpg", quality=80)
                shots.append(f"{lab}-{name}.jpg")
        info["results"][lab] = {"site_built": bool(r["built"]), "screenshots": shots}
    (d / "info.json").write_text(json.dumps(info, indent=1))
(ROOT / "experiments/study-4/review/key.json").write_text(json.dumps(key, indent=1))
pids = sorted(key)
for i in range(2):
    chunk = pids[i * 10:(i + 1) * 10]
    with zipfile.ZipFile(ROOT / f"experiments/study-4/review/batch{i + 1}.zip", "w") as z:
        for pid in chunk:
            for f in sorted((OUT / pid).iterdir()):
                z.write(f, f"{pid}/{f.name}")
print(len(pids), "pairs;", sum(1 for _ in OUT.rglob("*.jpg")), "screenshots")
