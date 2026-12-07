# NavTransfer-Bench v0.1: first baselines (test split, 20 tasks x 2 repeats)

No new runs: these are the 120 Study 3 results (Gemini, Nov 30) scored with the current scorer (checks v11),
next to the blind human/AI review of the same results (`experiments/study-3/review/`).
Script-free reproduction: `experiments/study-3/results.json` + `experiments/study-3/checker-v11/v11-eval.json`.

| Arm | Bench pass (v11) | pass@2 | pass^2 | Review: works | Review pass@2 | Pass AND works | Tokens (all 40 runs) | Tokens per review-"works" | Mean rounds |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| prompt (one shot) | 9/40 (0.23) | 0.35 | 0.10 | 15/40 | 0.55 | 6 | 1.26M | 84k | 1.0 |
| loop (repair with checker feedback) | 12/40 (0.30) | 0.35 | 0.25 | 15/40 | 0.55 | 8 | 2.02M | 134k | 4.5 |
| loop-fresh (restart on failure) | 11/40 (0.28) | 0.35 | 0.20 | 8/40 | 0.30 | 7 | 1.97M | 246k | 4.0 |

## What this shows

1. **The loop's advantage mostly came from the old checker.** Under checks v9 (what the agents saw while looping),
   loop-fresh had 22 passes and beat one-shot clearly (12 tasks better vs 1, p = 0.003). Under v11 the three arms are
   almost level (9 / 12 / 11), and by blind review loop-fresh is the *worst* arm (8 works vs 15).
2. **The agent learns the checker, not the task.** loop-fresh: 22 v9 passes, only 7 that reviewers call working.
   Late passes (many repair rounds) are much less often real (SCORER.md). This is the same pattern the literature
   calls plausible-but-incorrect patches / reward hacking (see `experiments/related-work-2026-12-05.md`).
3. **Cost.** Loops spend ~1.6x the tokens of one shot for the same number of review-"works" results.
4. **Recall is the open problem.** Reviewers call 38/120 results working; the scorer passes only 21 of those
   (recall 0.55). Many "works" results fail on a check the reviewers do not care about.

## Caveat: the test split is no longer clean

Checks v10 and v11 were designed after reading Study 3's review, so the v11 numbers above are on the scorer's
development data. Before reporting bench results as held-out, v0.2 should either
(a) move these 20 tasks to dev and draw a new 20-task test split with the recorded rule
(`experiments/study3_make_tasks.py`, repos pushed after 2026-12-02), or
(b) freeze the scorer now and only report test-split numbers for *new* agents.
