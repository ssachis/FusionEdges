# Study 3 — does the checker loop replicate on fresh tasks, and does a fresh start help?

**Why.** Study 2 found the checker feedback loop beat the plain agent (27/60 vs 16/60; better on 10 tasks, worse on 0,
p = 0.002). Two weaknesses remain:

1. The loop was designed by looking at Study 1's failures **on the same 30 tasks** it was then tested on.
2. Looking at each round separately, repairs fixed very few runs: the first round passed 19 of 60, then rounds 2–6 passed
   1, 1, 3, 2, 1 of the runs still failing (about 4% per round). The Debugging Decay Index paper (Adnan & Kuhn 2025) sees
   the same pattern across 18 models and recommends a **fresh start**: when debugging stops making progress, throw the
   attempt away and begin again with no history. In Study 2, all 33 loop runs that failed had at least two rounds in
   a row with the same failing checks, and 16 of them failed the same way in every round. One risk, recorded here:
   6 of the 8 loop runs that passed after round 1 also had such a repeat before they passed, so a fresh start could
   cut some of those short.

Study 3 checks whether the loop still wins on new tasks, and tests that copied idea.

## Arms
| Arm | What runs | Request ceiling |
|---|---|---|
| Agent alone (`prompt`) | Study 1/2's arm, unchanged: 1 request + up to 2 repairs (build and browser errors only) | 3 |
| Feedback loop (`loop`) | Study 2's loop (same code; its feedback now comes from checker v9): every repair gets the full checker verdict and screenshots, until it passes | 6 |
| Loop + fresh start (`loop-fresh`) | Same loop. After **2 rounds in a row with exactly the same failing checks**, the project is reset to the untouched host (`git reset --hard` to the baseline commit) and the round-1 request is sent again with no history. Copied from the Debugging Decay Index paper | 6 |

Some answers get cut off mid-file; those get a "continue" request in every arm alike, as in Study 2, so the request
count can go above the ceiling.

## Tasks (fresh)
- **10 new React hosts × 2 new Next.js donors = 20 tasks.** Every repo was pushed on 2026-11-06 or later and has never
  appeared in any FusionEdges task file.
- They were chosen by a fixed rule (`experiments/study3_make_tasks.py`): recorded GitHub searches, candidates shuffled
  with seed 261130. Hosts must build and show 2 preserved headings at 1280px and 390px (same rule as Study 1's
  replacements). Donors are pinned by commit and by the navbar file's sha256. Each host and each donor is used exactly
  twice.
- The search snapshots and every rejected candidate are saved in `experiments/study-3/`.
- The prompt template and acceptance contract are Study 1/2's exactly; only the file names and preserved texts change.

## Controls
- Model `gemini-3.5-flash-lite`, free tier, no fallback. Memory/RAG off in every arm.
- Verdict: `strict_success`, Study 1's definition, but scored by **checker v9** (Study 2 used v5). New since Study 2: `kept` (the rest of the site must survive: no gutted or deleted pages, no removed CSS the site still uses), `single` v7 (a navbar rendered both in the root and in a page fails), a contrast check on navbar text, and Node built-ins are no longer counted as missing packages. They were added after Study 2's runs passed results that were really broken. The checker and its feedback are the same in every arm, so the comparison is fair, but Study 3's success rates are not directly comparable with Study 2's.
- 2 repeats per arm → **120 runs**. Run order is randomised but the same on every resume.
- Frozen code (`code_sha256`, set by `study3_make_tasks.py --freeze` after the smoke test). Any later code change is
  refused.
- A run cut short by the quota, or by a full disk, is redone later and its tokens still count (same rule as Study 1/2).

## Measures (fixed before running)
- **Primary 1 (replication):** loop vs agent alone. Per task, the share of runs with `strict_success`; each task counts
  once; exact two-sided sign test over tasks, ties dropped. Direction predicted: loop better.
- **Primary 2 (copied approach):** loop-fresh vs loop, same test. No direction predicted.
- **Secondary:** loop-fresh vs agent alone; tokens per working result (all tokens, including redone attempts);
  **success within a token budget** (Olausson et al. 2024 pass@t: the share of runs that pass using ≤ B tokens, for
  B = 10k–80k); **pass@2 and pass^2** (Chen et al. 2021; Yao et al. 2024); host regressions; the round each run passes
  at; fresh starts, and how many runs pass after one.
- **Quality:** a blinded side-by-side review of a sample of runs, rated by people (not only AI reviewers).

## Honest limits (report all of them)
- 20 tasks: a small effect will not reach significance. Study 2's effect (10 better, 0 worse out of 30) would show up
  as about 7–0 here (p ≈ 0.016).
- loop-fresh was designed from Study 2's round data, on Study 2's tasks, but it is **tested only on fresh tasks**.
- Requiring hosts that build and render pushes the sample towards simpler sites.
- 2 repeats are not independent samples.
- `strict_success` agreed with the blinded review on only 76% of Study 2 runs (precision 0.70, recall 0.65): report
  the review alongside the checker.
- The checker changed between Study 2 (v5) and Study 3 (v9): Study 3 checks replication of the *direction* of the
  loop's effect, not Study 2's exact rates.

## How to run (one day, 3 workers)
1. `experiments/run-study3-tasks.command` (no AI, about 30–90 min): finds the 10 hosts. The donors are already chosen.
2. `experiments/run-study3-smoke.command` (about 5 min, a few AI requests): one task through `loop-fresh`, which forces
   a fresh start to check that the reset works.
3. `python3 experiments/study3_make_tasks.py --freeze`, then commit the frozen spec.
4. `experiments/run-study3-parallel.command`: 3 workers, one key each. Double-click again after a quota stop.
5. `python3 experiments/study3_analyze.py` → `experiments/study-3/results.json`.

Rough budget, from Study 2: agent alone ≈ 21k tokens a run, loop ≈ 41k, loop-fresh ≈ 41k. That's 40 runs per arm,
≈ 4.1M tokens in total, about what Study 2 used in one day on 3 keys.
