"""Study 4 analysis (copy of study3_analyze.py; arms prompt, loop, loop-hidden; see study-4-fresh.json) (no AI calls). Same code as study2_analyze.py plus the
metrics from the papers (pass@2, pass^2, success within a token budget).

Primary: per task, share of runs with strict_success; (1) loop vs agent alone, (2) loop-fresh vs loop; each task counts
once; exact two-sided sign test over tasks (ties dropped). Secondary: loop-fresh vs agent alone; tokens per working
result (ALL tokens, including redone attempts); pass@2 / pass^2 (Chen et al. 2021; Yao et al. 2024); success within a
token budget (Olausson et al. 2024 pass@t); host regressions; rounds and fresh starts used.

    python3 experiments/study4_analyze.py      -> prints the result, writes experiments/study-4/results.json
"""
import glob, json, math, sqlite3, statistics, sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from fusionedges.evidence import strict_success  # noqa: E402

SPEC = ROOT / "experiments/study-4-fresh.json"
spec = json.loads(SPEC.read_text())
NAME = spec["name"]
ARMS = spec["conditions"]
cells = {}
for f in sorted(glob.glob(str(ROOT / f"experiments/progress/{NAME}*.json"))):
    if f.endswith(".manifest.json"):
        continue
    for k, v in json.loads(Path(f).read_text()).items():
        if not k.startswith("pair|"):
            assert cells.get(k, v) == v, f"conflicting record for {k}"
            cells[k] = v
expected = {f"r{r}|t{t}|{a}" for r in range(1, spec["repeats"] + 1) for t in range(1, len(spec["tasks"]) + 1) for a in ARMS}
missing = sorted(expected - set(cells))
partial = "--partial" in sys.argv
if missing and not partial:
    sys.exit(f"Study 4 is not complete: {len(missing)} of {len(expected)} cells missing, e.g. {missing[:3]}. "
             f"(--partial prints what exists so far; it is not the result.)")

db = sqlite3.connect(f"file:{ROOT / 'output/runs.db'}?mode=ro", uri=True)
db.row_factory = sqlite3.Row
metric = {r["run_id"]: dict(r) for r in db.execute("SELECT * FROM run_metrics WHERE run_id IN (%s)" %
                                                      ",".join("?" * len(cells)), list(cells.values()))} if cells else {}

runs = []
for key, rid in cells.items():
    rep, t, arm = key.split("|")
    rec = json.loads((ROOT / "output" / rid / "run.json").read_text())
    m = metric.get(rid) or {}
    a = rec.get("agent") or {}
    lp = a.get("loop") or {}
    tokens = int(m.get("tokens_total") or ((a.get("input_tokens") or 0) + (a.get("output_tokens") or 0)))
    runs.append({"cell": key, "run_id": rid, "repeat": int(rep[1:]), "task": int(t[1:]), "arm": arm,
                 "task_id": spec["tasks"][int(t[1:]) - 1]["id"], "strict_success": bool(strict_success(rec)),
                 "built": bool((rec.get("build") or {}).get("ok")), "host_regression": bool(m.get("host_regression")),
                 "tokens": tokens, "seconds": float(m.get("seconds_total") or rec.get("seconds") or 0),
                 "requests": a.get("api_calls") or 0, "rounds_used": lp.get("rounds_used"),
                 "loop_passed": lp.get("passed"), "round_failures": [r_.get("failures") for r_ in lp.get("rounds", [])],
                 "fresh_starts": lp.get("fresh_starts") or 0,
                 "parallel_winner": (a.get("parallel") or {}).get("winner"),
                 "parallel_chosen_by": (a.get("parallel") or {}).get("chosen_by"), "has_metrics": bool(m)})

used = set(cells.values())
extra, extra_n = Counter(), Counter()
for f in glob.glob(str(ROOT / f"experiments/progress/{NAME}*.attempts.jsonl")):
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


share = {}
for r in runs:
    share.setdefault(r["task"], {}).setdefault(r["arm"], []).append(r["strict_success"])
share = {t: {a: sum(v) / len(v) for a, v in d.items()} for t, d in share.items()}


def compare(treated, base):
    both = [s for s in share.values() if treated in s and base in s]
    w = sum(1 for s in both if s[treated] > s[base])
    l = sum(1 for s in both if s[treated] < s[base])
    return {"treated": treated, "baseline": base, "tasks": len(both), "treated_better": w, "baseline_better": l,
            "tied": len(both) - w - l, "sign_test_two_sided_p": sign_test(w, l)}


summary = {}
for a in ARMS:
    xs = [r for r in runs if r["arm"] == a]
    if not xs:
        continue
    works = sum(x["strict_success"] for x in xs)
    tok_all = sum(x["tokens"] for x in xs) + extra[a]
    s = {"runs": len(xs), "strict_success": works, "strict_success_rate": works / len(xs),
         "tasks_with_any_success": len({x["task"] for x in xs if x["strict_success"]}),
         "built": sum(x["built"] for x in xs), "host_regression": sum(x["host_regression"] for x in xs),
         "tokens_median": statistics.median(x["tokens"] for x in xs), "tokens_mean": statistics.mean(x["tokens"] for x in xs),
         "requests_mean": statistics.mean(x["requests"] for x in xs),
         "redone_attempts": extra_n[a], "redone_attempt_tokens": extra[a], "tokens_all_attempts": tok_all,
         "tokens_per_working_result": tok_all / works if works else None,
         "seconds_median": statistics.median(x["seconds"] for x in xs), "runs_missing_metrics": sum(1 for x in xs if not x["has_metrics"])}
    by_task = {}
    for x in xs:
        by_task.setdefault(x["task"], []).append(x["strict_success"])
    nc = [(len(v), sum(v)) for v in by_task.values()]
    s["pass@2"] = sum(1 - (math.comb(n - c, 2) / math.comb(n, 2) if n - c >= 2 else 0) for n, c in nc) / len(nc) if all(n >= 2 for n, _ in nc) else None
    s["pass^2"] = sum(math.comb(c, 2) / math.comb(n, 2) for n, c in nc) / len(nc) if all(n >= 2 for n, _ in nc) else None
    s["success_within_tokens"] = {b: sum(1 for x in xs if x["strict_success"] and x["tokens"] <= b) / len(xs)
                                  for b in (10000, 20000, 30000, 40000, 60000, 80000)}
    if a in ("loop", "loop-fresh", "loop-hidden", "parallel"):
        s["passed_at_round"] = dict(Counter(x["rounds_used"] for x in xs if x["loop_passed"]))
        first = Counter(k for x in xs for k in ((x["round_failures"] or [[]])[0] or []))
        fixed = Counter()
        for x in xs:
            if x["loop_passed"] and x["round_failures"]:
                for k in x["round_failures"][0] or []:
                    fixed[k] += 1
        s["round1_failures"] = dict(first)
        s["recovered_from"] = dict(fixed)
        s["fresh_starts"] = sum(x["fresh_starts"] for x in xs)
        s["passed_after_fresh_start"] = sum(1 for x in xs if x["loop_passed"] and x["fresh_starts"])
    if a == "parallel":
        s["winner"] = dict(Counter(str(x["parallel_winner"]) for x in xs))
        s["chosen_by"] = dict(Counter(x["parallel_chosen_by"] for x in xs))
    summary[a] = s

comparisons = [compare(t, b) for t, b in (("loop", "prompt"), ("loop-hidden", "loop"), ("loop-hidden", "prompt"))
               if t in summary and b in summary]
result = {"study": NAME, "code_sha256": spec["code_sha256"], "complete": not missing, "tasks": len(share),
          "runs": len(runs), "primary": comparisons[0] if comparisons else None, "comparisons": comparisons,
          "arms": summary, "per_task": {spec["tasks"][t - 1]["id"]: share[t] for t in sorted(share)}, "runs_detail": runs}
out = ROOT / "experiments/study-4" / ("results.json" if not missing else "results-partial.json")
out.parent.mkdir(parents=True, exist_ok=True)
out.write_text(json.dumps(result, indent=1))

label = {"prompt": "Agent alone", "loop": "Feedback loop", "loop-fresh": "Loop + fresh start", "loop-hidden": "Loop, hidden checks"}
cols = [a for a in ARMS if a in summary]
print(f"{'PARTIAL — ' if missing else ''}Study 4: {len(share)} tasks, {len(runs)} runs\n")
print(f"{'':28}" + "".join(f"{label.get(a, a):>20}" for a in cols))
rows = [("Strict success (runs)", lambda s: f"{s['strict_success']}/{s['runs']}"),
        ("Strict success rate", lambda s: f"{s['strict_success_rate']:.0%}"),
        ("Tasks with >=1 success", lambda s: f"{s['tasks_with_any_success']}/{len(spec['tasks'])}"),
        ("Built", lambda s: f"{s['built']}/{s['runs']}"),
        ("Host regression", lambda s: f"{s['host_regression']}/{s['runs']}"),
        ("Mean AI requests / run", lambda s: f"{s['requests_mean']:.1f}"),
        ("Median tokens / run", lambda s: f"{s['tokens_median']:,.0f}"),
        ("Tokens per working result", lambda s: f"{s['tokens_per_working_result']:,.0f}" if s["tokens_per_working_result"] else "-"),
        ("Median seconds / run", lambda s: f"{s['seconds_median']:.0f}"),
        ("pass@2 (any of 2 runs)", lambda s: f"{s['pass@2']:.0%}" if s["pass@2"] is not None else "-"),
        ("pass^2 (both runs)", lambda s: f"{s['pass^2']:.0%}" if s["pass^2"] is not None else "-"),
        ("Success within 40k tokens", lambda s: f"{s['success_within_tokens'][40000]:.0%}")]
for name, fn in rows:
    print(f"{name:28}" + "".join(f"{fn(summary[a]):>20}" for a in cols))
print()
for c in comparisons:
    print(f"{label.get(c['treated'], c['treated'])} vs {label.get(c['baseline'], c['baseline'])}: better on {c['treated_better']} tasks, worse on "
          f"{c['baseline_better']}, tied on {c['tied']}. Sign test p = {c['sign_test_two_sided_p']:.3f}")
for a in ("loop", "loop-hidden"):
    if a in summary:
        print(f"\n{label.get(a, a)}: passed at round {summary[a]['passed_at_round']}; recovered from {summary[a]['recovered_from']}"
              f"; fresh starts {summary[a]['fresh_starts']} (passes after one: {summary[a]['passed_after_fresh_start']})")
print(f"\nWritten: {out}")
