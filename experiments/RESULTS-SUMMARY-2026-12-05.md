# FusionEdges: what we found and how (Dec 5, 2026)

Only *study* batches (EVIDENCE.md) back a claim. All numbers: Gemini free tier, navbar from a Next.js donor into a
React host, 2 runs per task, blind review by 4 blinded reviewers (+ Sachi's own ratings on Study 2 pairs).

## Claims, with the evidence behind each

| # | Claim | Evidence | Strength |
| --- | --- | --- | --- |
| 1 | Rules-first FusionEdges (port + adaptive) did **not** beat the agent alone, and cost ~3x the tokens per working result | Study 1, 30 fresh tasks: 13 vs 14 strict successes of 60; 5 tasks better vs 7 worse (p = 0.77); 289k vs 97k tokens per working result | Solid negative result |
| 2 | A repair loop driven by the checker looks like a big win **by the checker** | Study 2 (30 tasks): 27 vs 16 strict successes, 10 tasks better vs 0 (p = 0.002). Study 3 (20 fresh tasks): loop-fresh better than one shot on 12 tasks vs 1 (p = 0.003) | Solid, but see 3 |
| 3 | By blind review the loop's gain is small or none | Review "works": Study 2 loop 25/60 vs one shot 21/60; Study 3 loop 15/40 = one shot 15/40, loop-fresh only 8/40 | Solid: main finding |
| 4 | The gap between 2 and 3 is the agent optimizing the checker | Study 3 loop-fresh: 22 checker passes (v9), 7 that reviewers call working; passes after many rounds are less often real (SCORER.md) | Good; mechanism still partly a hypothesis |
| 5 | Better checks fix precision, not recall | Checker vs review, Study 3: precision 0.44 -> 0.66 (v9 -> v11), recall stuck at 0.55; Study 2 (out of sample for v10): precision 0.70 -> 0.85 | Solid; v10/v11 were tuned on Study 3 |
| 6 | Loops cost more for the same real outcome | Study 3 tokens per review-"works": one shot 84k, loop 134k, loop-fresh 246k | Solid |
| 7 | NavTransfer-Bench works as a harness | 50/50 tasks download and build; do-nothing agent 0/50; first baselines in bench/BASELINES.md | Solid |

## New today (no tokens used)

- **A recall bug in the scorer.** In 34 results that reviewers call working but the checker fails, the most common
  reason (18) is "unexpected visibility" of the `[data-fe-transfer]` marker. Cause found in the code: the marker sits
  on a wrapper `<div>` around a `position: fixed` header, the wrapper collapses to 0 px, and Playwright reports it
  as hidden though the navbar is on screen. Other misses also point at fixed/transparent navbars ("no navbar
  visible" on phone, "text unreadable" for a navbar that is transparent over a hero).
- **Candidate fix v13** (`fusionedges/contracts.py`, off unless `FUSIONEDGES_MARKER_DESCENDANTS=1`): count the marker
  visible when something inside it is. Upper bound from the stored runs: it can flip 13 results, 5 that reviewers
  call working and 8 "partly". So it should lift recall (Study 3 at most 0.55 -> 0.63) and may cost some precision.
  Measure for real on the Mac: `python3 experiments/checker-v13-marker/eval.py` (no AI, uses the built sites).
- **Why this matters for the loop:** in loop runs the agent is told a visible navbar "is not visible", then edits
  App.jsx or restyles the navbar to satisfy the checker; this is one concrete path from wrong feedback to the
  "kept" (host gutted) failures in late rounds. Hypothesis, tested by Study 4 below.

## Proposed next study (only if it serves the goal)

The goal is a checker good enough to drive an agent (and to ship as the MCP tool). The open question that decides
that: **does checker feedback help beyond simply trying again, and does the help survive checks the agent never
saw?** One study answers both, in the style of Olausson et al. (equal budget) and SWE-bench (held-out tests):

**Study 4 (draft, not frozen)**: 20 fresh tasks (repos pushed after 2026-12-02, same recorded rule), scorer frozen
first (v11 + v13 if it holds up), 2 repeats, 3 arms, ~120 runs (Study 3 size, about 5M tokens on the 3 free keys):
- `best-of-n`: independent one-shots until the loop's median token budget is spent; pick by checker
- `loop-visible`: repair loop seeing all checks (as Study 3)
- `loop-hidden`: repair loop seeing only build + mount + kept; scored on all checks
Primary: review "works" per task (sign test), loop-visible vs best-of-n. Secondary: hidden-minus-visible gap
(= how much of the loop's pass rate is checker-fitting), tokens per review-"works".

What it adds: if the loop beats best-of-n under blind review, the checker is worth shipping as feedback; if not,
the product should use the checker to *select* among cheap attempts, not to steer a loop. Either way it settles
claim 3/4 and gives the bench a clean held-out split.
