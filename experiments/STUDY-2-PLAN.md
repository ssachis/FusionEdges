# Study 2 — does checker feedback make the agent succeed?

**Question.** Study 1 found that FusionEdges' rules did not beat a plain agent (13/60 vs 14/60). It also showed *why
the agent fails*: of its 46 failed runs, **19 stopped while a check it was never told about still failed** (its repair
loop only saw the build and the browser), 10 ran out of its 2 repairs, 14 ended with a failing build, and 3 hit an npm
peer-dependency conflict the loop gave up on. Study 2 asks: if the agent is told **exactly what the final verdict
says**, and keeps going until it passes, does it succeed more often, and at what token cost?

## Arms
| Arm | What runs | Round ceiling |
|---|---|---|
| Agent alone (`prompt`) | Study 1's arm, unchanged: 1 request + up to 2 repairs fed by build errors and browser problems | 3 |
| Feedback loop (`loop`) | **One agent per pair.** Same first request. Each repair gets the **full verdict**: every failing check with how to fix it, install/build output, current files, package.json, and desktop + phone screenshots when the browser check fails. It keeps going until the component passes every check (up to 6 rounds). | 6 |

Pairs run in parallel: 3 workers (one API key each) each take every third task. An answer cut off mid-file gets a
"continue" request on top, in both arms alike, so requests per run can exceed the round ceiling (reported as-is).

**History.** A first launch (`study-2-feedback`) crashed after 9 runs on a runner bug. A second (`study-2-loop`) also
ran 3 agents on the *same* pair as a third arm; that is not the intended design and was dropped after 62 runs (no code
change). A third (`study-2-one-agent`) was stopped before any run finished, to fix the file-block parser: models often skip `<<<END>>>`, and the strict parser silently dropped those files in both arms (41 of Study 1's 60 agent-alone runs lost at least one file this way; report it as a Study 1 limitation). All three are development history, not evidence. This study is `study-2-final`.

## Tasks and controls
- **Tasks:** Study 1's 30 pinned tasks, unchanged (15 React hosts × 2 Next.js donors, navbar, frozen acceptance
  contract, pinned commits and donor file hashes).
- **Model:** `gemini-3.5-flash-lite`, free tier, no fallback. Memory/RAG off in every arm.
- **Verdict:** `strict_success`, Study 1's definition, unchanged. The loop's feedback comes from `fusionedges/checker.py`,
  which calls the same functions as the final verdict, so feedback and grading cannot disagree.
- **Repeats:** 2 per arm → 120 runs. Randomised order, the same on every resume.
- **Quota:** a run cut short by the quota (now also inside a repair round, in every arm alike) is redone later and its
  tokens still count.
- **Frozen code:** `code_sha256` in `study-2-final.json`. Any code change is refused by the strict lane.

## Measures (fixed before running)
- **Primary:** loop vs agent alone. Per task, share of runs with `strict_success`; each task counts once; exact
  two-sided sign test over tasks (ties dropped).
- **Cost:** tokens per working result (all tokens, including redone attempts ÷ runs that work), median tokens and
  requests per run, wall time.
- **Mechanism:** round at which runs pass; which round-1 failures the loop recovered from; host regressions.

## Honest limits (report all of them)
- The loop was **designed from Study 1's failure analysis on these same 30 tasks**. The agent-alone arm's code is
  unchanged, but the treatment is not blind to the tasks. A fresh-task replication (or a second framework pair) is the
  next study.
- The loop has a higher request ceiling than agent alone (6 vs 3). A gain could come partly from more attempts, not
  only better feedback. The `rounds` and `recovered_from` breakdown separates "fixed the check it was told about" from
  "just tried again".
- `strict_success` checks the contract and the browser, not taste: a blinded side-by-side review of a sample, as in
  Study 1, is still needed for "does it look like the donor".
- 2 repeats per task are not independent.

## How to run
1. `experiments/run-study2-smoke.command` (once, about 5 minutes): one task, outside the study, checks the loop end to end
   and that Gemini accepts the screenshots.
2. `experiments/run-study2-parallel.command`: 3 workers with 3 keys; double-click again after a quota stop.
3. `python3 experiments/study2_analyze.py` → `experiments/study-2/results.json`.

Rough budget: agent alone used about 23k tokens/run in Study 1; expect roughly 2× for the loop,
about 3–4M tokens in total, so plan on 1–3 days of free-tier quota across 3 keys.
