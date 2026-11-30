"""Re-score FusionEdges Study 1 and Study 2 under metrics used in related papers.

Run: python3 -I lit_metrics.py /home/claude/fusionedges/experiments > lit_metrics.json
"""
import json, math, random, sys, collections
from math import comb

EXP = sys.argv[1]
s1 = json.load(open(f"{EXP}/study-1/results.json"))
s2 = json.load(open(f"{EXP}/study-2/results.json"))
rev = json.load(open(f"{EXP}/study-2/review/review-results.json"))
out = {}

def wilson(k, n, z=1.96):
    p = k / n; d = 1 + z*z/n
    c = (p + z*z/(2*n)) / d; h = z*math.sqrt(p*(1-p)/n + z*z/(4*n*n)) / d
    return [round(c-h, 3), round(c+h, 3)]

def sign_p(a, b):
    n = a + b; k = min(a, b)
    return min(1.0, 2*sum(comb(n, i) for i in range(k+1)) / 2**n)

def by_task(runs, arm):
    t = collections.defaultdict(list)
    for r in runs:
        if r["arm"] == arm: t[r["task_id"]].append(r)
    return t

def pass_at_k(n, c, k):   # Chen et al. 2021 unbiased estimator
    return 1.0 if n - c < k else 1 - comb(n-c, k)/comb(n, k)

def pass_hat_k(n, c, k):  # tau-bench (Yao et al. 2024)
    return comb(c, k)/comb(n, k) if c >= k else 0.0

# ---------- 1. headline with uncertainty ----------
head = {}
for name, d in [("study1", s1), ("study2", s2)]:
    for arm, a in d["arms"].items():
        k, n = a["strict_success"], a["runs"]
        head[f"{name}/{arm}"] = {"success": k, "runs": n, "rate": round(k/n, 3), "wilson95": wilson(k, n),
                                 "tokens_mean": round(a["tokens_mean"]), "tokens_per_working": round(a["tokens_per_working_result"])}
out["headline"] = head

# paired cluster bootstrap over tasks (Study 2 loop - prompt)
rng = random.Random(261103)
tp = by_task(s2["runs_detail"], "prompt"); tl = by_task(s2["runs_detail"], "loop")
tasks = sorted(tp)
diffs = []
for _ in range(20000):
    samp = [rng.choice(tasks) for _ in tasks]
    dl = sum(sum(r["strict_success"] for r in tl[t]) for t in samp) / sum(len(tl[t]) for t in samp)
    dp = sum(sum(r["strict_success"] for r in tp[t]) for t in samp) / sum(len(tp[t]) for t in samp)
    diffs.append(dl - dp)
diffs.sort()
out["study2_diff_bootstrap"] = {"point": round(27/60-16/60, 3), "ci95": [round(diffs[500], 3), round(diffs[19500], 3)]}

# ---------- 2. pass@k / pass^k ----------
pk = {}
for name, d in [("study1", s1), ("study2", s2)]:
    for arm in d["arms"]:
        t = by_task(d["runs_detail"], arm)
        nc = [(len(v), sum(r["strict_success"] for r in v)) for v in t.values()]
        pk[f"{name}/{arm}"] = {f"pass@{k}": round(sum(pass_at_k(n, c, k) for n, c in nc)/len(nc), 3) for k in (1, 2)}
        pk[f"{name}/{arm}"].update({f"pass^{k}": round(sum(pass_hat_k(n, c, k) for n, c in nc)/len(nc), 3) for k in (1, 2)})
# pooled agent-alone arm: Study 1 + Study 2 prompt, n=4 per task (note parser fix between them)
pool = collections.defaultdict(list)
for d in (s1, s2):
    for r in d["runs_detail"]:
        if r["arm"] == "prompt": pool[r["task_id"]].append(r)
nc = [(len(v), sum(r["strict_success"] for r in v)) for v in pool.values()]
pk["pooled_prompt_n4"] = {f"pass@{k}": round(sum(pass_at_k(n, c, k) for n, c in nc)/len(nc), 3) for k in (1, 2, 3, 4)}
pk["pooled_prompt_n4"].update({f"pass^{k}": round(sum(pass_hat_k(n, c, k) for n, c in nc)/len(nc), 3) for k in (1, 2, 3, 4)})
pk["pooled_prompt_n4"]["tasks_never_solved"] = sum(1 for n, c in nc if c == 0)
out["pass_k"] = pk

# ---------- 3. where the loop's gain comes from ----------
loop = [r for r in s2["runs_detail"] if r["arm"] == "loop"]
prm = [r for r in s2["runs_detail"] if r["arm"] == "prompt"]
par = collections.Counter(len(r["round_failures"]) for r in loop if r["strict_success"])
out["loop_decomposition"] = {
    "loop_pass_round1": par[1],
    "prompt_pass_first_request": sum(1 for r in prm if r["strict_success"] and r["requests"] == 1),
    "loop_pass_by_round3": sum(par[i] for i in (1, 2, 3)),
    "prompt_total": sum(r["strict_success"] for r in prm),
    "loop_pass_rounds4to6": sum(par[i] for i in (4, 5, 6)),
    "loop_total": sum(r["strict_success"] for r in loop),
    "passed_at_round": dict(sorted(par.items())),
}

# ---------- 4. debugging decay (Adnan & Kuhn 2025) ----------
remaining = 60; eff = []
for t in range(1, 7):
    s = par.get(t, 0); eff.append({"round": t, "at_risk": remaining, "passed": s, "effectiveness": round(s/remaining, 3)}); remaining -= s
# least-squares fit of ln E(t) = ln E0 - lambda t on repair rounds t>=1 (attempt index = round-1) with nonzero E
pts = [(e["round"]-1, math.log(e["effectiveness"])) for e in eff if e["effectiveness"] > 0]
mx = sum(x for x, _ in pts)/len(pts); my = sum(y for _, y in pts)/len(pts)
slope = sum((x-mx)*(y-my) for x, y in pts)/sum((x-mx)**2 for x, _ in pts)
out["debugging_decay"] = {"per_round": eff, "lambda": round(-slope, 3), "E0_fit": round(math.exp(my - slope*mx), 3),
                          "drop_round1_to_round2_pct": round(100*(1-eff[1]["effectiveness"]/eff[0]["effectiveness"]), 1),
                          "mean_repair_effectiveness_r2_6": round(sum(e["passed"] for e in eff[1:])/sum(e["at_risk"] for e in eff[1:]), 3)}

# ---------- 5. equal-token-budget comparison (Olausson et al. pass@t, Kapoor et al.) ----------
# Loop: success within budget B = loop runs that passed using <= B tokens (the loop stops at first pass).
# Resample: per task, draw agent-alone runs (with replacement, from the pooled n=4 and from Study 2 only),
# pay each run's tokens, stop at first strict success or when the next run would exceed B.
def resample_curve(pool_runs, budgets, trials=4000, seed=7):
    rng = random.Random(seed); res = {}
    for B in budgets:
        succ = 0; tot = 0
        for t, runs in pool_runs.items():
            for _ in range(trials // 10):
                spent = 0; ok = False
                while True:
                    r = rng.choice(runs)
                    if spent + r["tokens"] > B: break
                    spent += r["tokens"]
                    if r["strict_success"]: ok = True; break
                succ += ok; tot += 1
        res[B] = round(succ/tot, 3)
    return res
budgets = [10000, 20000, 30000, 40000, 50000, 60000, 80000, 100000]
loop_curve = {B: round(sum(1 for r in loop if r["strict_success"] and r["tokens"] <= B)/60, 3) for B in budgets}
out["equal_budget"] = {"budgets": budgets, "loop": loop_curve,
                       "resample_pooled_n4": resample_curve(pool, budgets),
                       "resample_study2_only": resample_curve(by_task(s2["runs_detail"], "prompt"), budgets),
                       "loop_mean_tokens": round(sum(r["tokens"] for r in loop)/60), "prompt_mean_tokens": round(sum(r["tokens"] for r in prm)/60)}

# ---------- 6. is the checker a valid metric? (vs blinded review) ----------
rows = rev["rows"]
tp_ = sum(1 for r in rows if r["strict_success"] and r["verdict"] == "works")
fp_ = sum(1 for r in rows if r["strict_success"] and r["verdict"] != "works")
fn_ = sum(1 for r in rows if not r["strict_success"] and r["verdict"] == "works")
tn_ = sum(1 for r in rows if not r["strict_success"] and r["verdict"] != "works")
n = tp_+fp_+fn_+tn_; po = (tp_+tn_)/n
pe = ((tp_+fp_)*(tp_+fn_) + (fn_+tn_)*(fp_+tn_))/n**2
by_arm = {}
for arm in ("prompt", "loop"):
    rr = [r for r in rows if r["arm"] == arm]
    by_arm[arm] = {"strict": sum(r["strict_success"] for r in rr), "review_works": sum(r["verdict"] == "works" for r in rr),
                   "strict_and_works": sum(r["strict_success"] and r["verdict"] == "works" for r in rr),
                   "strict_but_not_works": sum(r["strict_success"] and r["verdict"] != "works" for r in rr)}
out["checker_vs_review"] = {"tp": tp_, "fp": fp_, "fn": fn_, "tn": tn_, "precision": round(tp_/(tp_+fp_), 3),
                            "recall": round(tp_/(tp_+fn_), 3), "agreement": round(po, 3), "cohen_kappa": round((po-pe)/(1-pe), 3),
                            "plausible_but_wrong_rate": round(fp_/(tp_+fp_), 3), "by_arm": by_arm,
                            "per_task_review": rev["per_task_review_works"]}
# combined metric: strict AND review works
rw = collections.defaultdict(lambda: collections.defaultdict(list))
for r in rows: rw[r["task"]][r["arm"]].append(r["strict_success"] and r["verdict"] == "works")
better_l = sum(1 for t in rw.values() if sum(t["loop"]) > sum(t["prompt"]))
better_p = sum(1 for t in rw.values() if sum(t["prompt"]) > sum(t["loop"]))
out["strict_and_review"] = {"loop_better": better_l, "prompt_better": better_p, "sign_p": round(sign_p(better_l, better_p), 3)}

# ---------- 7. cost-accuracy points (Kapoor et al.) ----------
out["pareto_points"] = [
    {"system": "S1 agent alone", "tokens_mean": round(s1["arms"]["prompt"]["tokens_mean"]), "success": round(s1["arms"]["prompt"]["strict_success_rate"], 3)},
    {"system": "S1 FusionEdges adaptive", "tokens_mean": round(s1["arms"]["adaptive"]["tokens_mean"]), "success": round(s1["arms"]["adaptive"]["strict_success_rate"], 3)},
    {"system": "S2 agent alone", "tokens_mean": round(s2["arms"]["prompt"]["tokens_mean"]), "success": round(s2["arms"]["prompt"]["strict_success_rate"], 3)},
    {"system": "S2 checker loop", "tokens_mean": round(s2["arms"]["loop"]["tokens_mean"]), "success": round(s2["arms"]["loop"]["strict_success_rate"], 3)},
]
print(json.dumps(out, indent=1))
