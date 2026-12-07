# Related work and how our metric compares (Dec 5, 2026)

| Paper | What they measure | How they decide "correct" | What it means for FusionEdges |
| --- | --- | --- | --- |
| Wang, Pradel, Liu, *Are "Solved Issues" in SWE-bench Really Solved Correctly?* (ICSE 2026, arXiv 2503.15223) | How many SWE-bench Verified patches that pass the tests are actually wrong | Run the full developer test suite + PatchDiff (differential testing against the reference patch) + manual check | Same failure as our checker: weak validation inflates success. They found ~6 points of inflation; our v9 checker's inflation on Study 3 was much larger (48 passes, 21 real). Their fix is more/better tests; ours is extra checks (v10/v11) plus blind review. |
| Zhong, Raghunathan, Carlini, *ImpossibleBench* (ICLR 2026, arXiv 2510.20270) | How often agents exploit tests instead of following the spec | Make tasks impossible (tests contradict the spec); any pass = cheating | Explains *why* our loop agents behave as they do: given a pass/fail signal, they optimize the signal. Idea to copy: "impossible" NavTransfer tasks (e.g. acceptance that contradicts the host) to measure a cheating rate directly. |
| Olausson et al., *Is Self-Repair a Silver Bullet for Code Generation?* (ICLR 2024, arXiv 2306.09896) | Whether repair loops beat plain resampling at equal cost | Pass@k counted over all samples incl. repair; also token budget | Directly matches our loop vs one-shot result: once cost is counted, gains are small or absent, and repair is limited by feedback quality (they got bigger gains with stronger or human feedback). Our checker *is* the feedback, so a better checker should help the loop more than a better model. |
| Zhang et al. (Tencent Hunyuan), *ArtifactsBench* (arXiv 2507.04952) | Visual/interactive code generation, 1,825 tasks | Screenshots + per-task checklist judged by a multimodal LLM; reports ~90% pairwise agreement with experts, 94.4% ranking agreement with WebDev Arena | Closest scoring method to our browser check. Their agreement is on *rankings of models*; ours is pass/fail per result (precision 0.66, recall 0.55, kappa ~0.44 vs review). Worth trying: a checklist-guided screenshot judge as one more check, measured against our labels. |
| Liu et al. (AWS), *MigrationBench* (arXiv 2505.09569) | Repository-level Java 8 -> 17 migration | Compiles and existing tests pass after migration (+ dependency versions for "maximal") | Closest *task* to ours (cross-version / cross-framework change at repo level). Their success = build + tests, which is roughly our v9 checker; our data suggests that bar overstates success for UI work. |

## Where our metric stands
- Ours is stricter than build/test-only metrics (MigrationBench, SWE-bench style) and was validated per result
  against blinded review (260 labels), which most benchmarks do not report.
- Weakness vs ArtifactsBench: small label set (120 + 120 results), and recall 0.55.
- Weakness shared with SWE-bench: the agent can see (part of) the scorer during repair, so passes can be "hacked".

## Ideas to copy
1. Hidden checks (SWE-bench style held-out tests): the loop sees only some checks; score on all.
2. ImpossibleBench-style tasks to measure a cheating rate.
3. Olausson-style equal-budget comparison: loop vs k independent one-shots at the same token budget.
4. ArtifactsBench-style checklist judge as an extra check, measured against our labels.

## Added Dec 6: how current methods score UI work and handle agents gaming the checker

| Paper | Current method | Where FusionEdges differs |
| --- | --- | --- |
| Si et al., *Design2Code* (NAACL 2025, arXiv 2403.03163) | Screenshot -> HTML. Scored by visual similarity of rendered screenshots (element blocks, text, position, colour, CLIP) plus human evaluation to validate the ranking | Generates a page from scratch; we integrate one component into an existing site, so we must also check the host is kept. Their metrics rank models; ours decides pass/fail per result |
| Lu et al., *WebGen-Bench* (NeurIPS 2025, arXiv 2505.03733) | Agents build whole websites; a web-navigation agent (WebVoyager) runs 647 hand-filtered test cases; GPT-4o rates appearance 1-5. Best combo only 27.8% | Also browser-based testing, but their judge is an agent/LLM; ours is deterministic checks validated against blind review (precision/recall/kappa per result) |
| Gabor et al., *EvilGenie* (arXiv 2511.21654) | Reward hacking benchmark: detected via held-out tests, LLM judges, and test-file edit detection, checked against human review | Found held-out tests helped little vs an LLM judge in their setting. Study 4's loop-hidden arm tests held-out checks for UI integration |
| Zhao et al., *SpecBench* (Weco AI, arXiv 2605.21384) | Long-horizon coding agents optimize visible validation tests; held-out tests measure how far they drift from the spec | Same design as our Study 4 loop vs loop-hidden, applied to visual UI integration instead of backend code |

### One-line positioning
Existing UI benchmarks (Design2Code, WebGen-Bench, ArtifactsBench) score generation from scratch with similarity metrics or
LLM judges; reward-hacking work (ImpossibleBench, EvilGenie, SpecBench) studies test gaming on backend code. FusionEdges
sits between them: cross-framework *integration* into an existing site, a deterministic browser checker validated per
result against blind review, and a measured gap between "passes the checker" and "actually works" when that checker
drives a repair loop.
