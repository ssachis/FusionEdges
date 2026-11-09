"""Study 1 analysis, exactly as fixed in experiments/STUDY-1-PLAN.md (no AI calls).

Primary: per task, share of runs with strict_success (all automatic checks + frozen contract), agent alone vs
FusionEdges adaptive; each task counts once; exact two-sided sign test over tasks (ties dropped).
Cost: AI tokens per run, and tokens per working result = ALL tokens spent (recorded runs + attempts that were
redone: quota, disk-full) / runs that work. Time: wall seconds per run.

    python3 experiments/study1_analyze.py      -> prints the result, writes experiments/study-1/results.json
"""
import glob, json, math, sqlite3, statistics, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fusionedges.evidence import strict_success  # noqa: E402  (the study's own definition)

spec = json.loads((ROOT / "experiments/study-1-navbar.json").read_text())
cells = {}
for f in sorted(glob.glob(str(ROOT / "experiments/progress/study-1-navbar.shard-*-of-3.json"))):
    for k, v in json.loads(Path(f).read_text()).items():
        if not k.startswith("pair|"):
            assert cells.get(k, v) == v, f"conflicting record for {k}"
            cells[k] = v
expected = {f"r{r}|t{t}|{a}" for r in (1, 2) for t in range(1, len(spec["tasks"]) + 1) for a in spec["conditions"]}
missing = sorted(expected - set(cells))
if missing:
    sys.exit(f"Study 1 is not complete: {len(missing)} cells missing, e.g. {missing[:3]}")

db = sqlite3.connect(f"file:{ROOT / 'output/runs.db'}?mode=ro", uri=True)
db.row_factory = sqlite3.Row
metric = {r["run_id"]: dict(r) for r in db.execute("SELECT * FROM run_metrics WHERE run_id IN (%s)" %
                                                      ",".join("?" * len(cells)), list(cells.values()))}

runs = []
for key, rid in cells.items():
    rep, t, arm = key.split("|")
    rec = json.loads((ROOT / "output" / rid / "run.json").read_text())
    m = metric.get(rid) or {}
    runs.append({"cell": key, "run_id": rid, "repeat": int(rep[1:]), "task": int(t[1:]), "arm": arm,
                 "task_id": spec["tasks"][int(t[1:]) - 1]["id"], "strict_success": bool(strict_success(rec)),
                 "built": bool((rec.get("build") or {}).get("ok")), "host_regression": bool(m.get("host_regression")),
                 "tokens": int(m.get("tokens_total") or 0), "seconds": float(m.get("seconds_total") or rec.get("seconds") or 0),
                 "routing": (rec.get("routing") or {}).get("status"), "has_metrics": bool(m)})

# tokens of attempts that were recorded but later redone (they still count)
used = set(cells.values())
extra = {a: 0 for a in spec["conditions"]}
extra_n = {a: 0 for a in spec["conditions"]}
for f in glob.glob(str(ROOT / "experiments/progress/study-1-navbar.shard-*-of-3.attempts.jsonl")):
    seen = set()
    for line in Path(f).read_text().splitlines():
        e = json.loads(line)
        if e.get("event") == "recorded" and e["run_id"] not in used and e["run_id"] not in seen:
            seen.add(e["run_id"])
            extra[e["condition"]] += int(e.get("tokens") or 0)
            extra_n[e["condition"]] += 1


def sign_test(wins, losses):
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


arms = {a: [r for r in runs if r["arm"] == a] for a in spec["conditions"]}
per_task = {}
for r in runs:
    per_task.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r["strict_success"])
share = {t: {a: sum(v) / len(v) for a, v in d.items()} for t, d in per_task.items()}
fe_better = sum(1 for s in share.values() if s["adaptive"] > s["prompt"])
agent_better = sum(1 for s in share.values() if s["adaptive"] < s["prompt"])
ties = len(share) - fe_better - agent_better

summary = {}
for a, xs in arms.items():
    works = sum(x["strict_success"] for x in xs)
    tok_all = sum(x["tokens"] for x in xs) + extra[a]
    summary[a] = {"runs": len(xs), "strict_success": works, "strict_success_rate": works / len(xs),
                  "tasks_with_any_success": len({x["task"] for x in xs if x["strict_success"]}),
                  "built": sum(x["built"] for x in xs), "host_regression": sum(x["host_regression"] for x in xs),
                  "tokens_median": statistics.median(x["tokens"] for x in xs),
                  "tokens_mean": statistics.mean(x["tokens"] for x in xs),
                  "zero_token_runs": sum(1 for x in xs if x["tokens"] == 0),
                  "redone_attempts": extra_n[a], "redone_attempt_tokens": extra[a],
                  "tokens_all_attempts": tok_all,
                  "tokens_per_working_result": tok_all / works if works else None,
                  "seconds_median": statistics.median(x["seconds"] for x in xs),
                  "seconds_mean": statistics.mean(x["seconds"] for x in xs),
                  "runs_missing_metrics": sum(1 for x in xs if not x["has_metrics"])}
if "adaptive" in arms:
    from collections import Counter
    summary["adaptive"]["stopped_at"] = dict(Counter(x["routing"] for x in arms["adaptive"]))

result = {"study": spec["name"], "code_sha256": spec["code_sha256"], "tasks": len(per_task), "runs": len(runs),
          "primary": {"fusionedges_better_tasks": fe_better, "agent_better_tasks": agent_better, "tied_tasks": ties,
                      "sign_test_two_sided_p": sign_test(fe_better, agent_better)},
          "arms": summary, "per_task": {spec["tasks"][t - 1]["id"]: share[t] for t in sorted(share)}, "runs_detail": runs}
out = ROOT / "experiments/study-1/results.json"
out.write_text(json.dumps(result, indent=1))

name = {"prompt": "Agent alone", "adaptive": "FusionEdges"}
print(f"Study 1: {len(per_task)} tasks, {len(runs)} runs\n")
print(f"{'':28}" + "".join(f"{name[a]:>16}" for a in arms))
rows = [("Strict success (runs)", lambda s: f"{s['strict_success']}/{s['runs']}"),
        ("Strict success rate", lambda s: f"{s['strict_success_rate']:.0%}"),
        ("Tasks with >=1 success", lambda s: f"{s['tasks_with_any_success']}/30"),
        ("Built", lambda s: f"{s['built']}/{s['runs']}"),
        ("Host regression", lambda s: f"{s['host_regression']}/{s['runs']}"),
        ("Median tokens / run", lambda s: f"{s['tokens_median']:,.0f}"),
        ("Runs with 0 tokens", lambda s: f"{s['zero_token_runs']}"),
        ("Tokens per working result", lambda s: f"{s['tokens_per_working_result']:,.0f}" if s['tokens_per_working_result'] else "-"),
        ("Median seconds / run", lambda s: f"{s['seconds_median']:.0f}")]
for label, fn in rows:
    print(f"{label:28}" + "".join(f"{fn(summary[a]):>16}" for a in arms))
print(f"\nPer task: FusionEdges better on {fe_better}, agent alone better on {agent_better}, tied on {ties}. "
      f"Sign test p = {result['primary']['sign_test_two_sided_p']:.3f}")
if "stopped_at" in summary.get("adaptive", {}):
    print("FusionEdges stopped at:", summary["adaptive"]["stopped_at"])
print(f"\nWritten: {out}")
