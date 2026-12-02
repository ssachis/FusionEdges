# How far can the score be trusted?

The benchmark scorer (`python -m fusionedges.bench score`) passes a result when the edited site builds, every applicable
static check passes, and the browser check passes at 1280 px and 390 px. This page measures it against blinded review.

## Agreement with blinded review

A result "really works" when a blinded reviewer, who saw desktop and phone screenshots, the navbar crop, the donor's
navbar source and the host texts that must survive, but not which method made it, judged it `works`.

| Data | Scorer | Passes | Really works | Precision | Recall | Cohen's kappa |
| --- | --- | --- | --- | --- | --- | --- |
| Study 2 (dev split, 120 results) | as run (checks v5) | 43 | 30 | 0.70 | 0.65 | 0.48 |
| Study 2 (dev split, 120 results) | v10 | 34 | 29 | 0.85 | 0.63 | 0.59 |
| Study 2 (dev split, 120 results) | **v11** | 34 | 29 | **0.85** | 0.63 | **0.59** |
| Study 3 (test split, 120 results) | as run (checks v9) | 48 | 21 | 0.44 | 0.55 | 0.21 |
| Study 3 (test split, 120 results) | v10 | 35 | 21 | 0.60 | 0.55 | 0.39 |
| Study 3 (test split, 120 results) | **v11** | 32 | 21 | **0.66** | 0.55 | **0.44** |

v10 adds one browser check, *is the navbar styled?*: links in the browser's default look, raw browser buttons, and
utility classes (Tailwind-style) in the markup that the page does not apply. It was designed after reading Study 3's
review, so Study 3 is its development data; **Study 2 is the out-of-sample test**, where it removed 9 passes, 8 of them
not working.

v11 adds a responsive check: elements whose breakpoint classes (`md:hidden`, `hidden md:flex`...) say they should be
hidden or shown at this screen width but are not, e.g. the mobile menu button showing on desktop. It removed 3 more
false passes on Study 3 and changed nothing on Study 2.

Scripts and per-result data: `experiments/study-{2,3}/checker-v10/` and `checker-v11/`. Two more checks were
tried and rejected because they removed working results: a donor-resemblance rule
(`experiments/checker-resemblance/`) and a host-style rule (`experiments/checker-v12-host-style/`).

## Known blind spots

- **Polish the browser check cannot see.** Of Study 3's 11 remaining false passes, most look like the donor's navbar
  but the donor's CSS restyled the host page, links sit flush against the edge or wrap, or text is dark on dark.
  A CSS-level host-style comparison was tried and rejected (it flags changes people do not see); a screenshot-based
  comparison of the host's own region is the next candidate.
- **Late passes.** Passes reached after many repair rounds are much less often real (Study 3, by blind review):

  | Pass reached | Passes | Really works |
  | --- | --- | --- |
  | Agent alone (at most 3 requests) | 10 | 60% |
  | Feedback loops, rounds 1-2 | 19 | 53% |
  | Feedback loops, rounds 3-6 | 19 | 26% |
  | After a fresh start (reset) | 11 | 18% |

  An agent that keeps retrying against the scorer finds its blind spots (verifier over-optimisation; Brown et al. 2024,
  *Large Language Monkeys*). Report the round or attempt count with every score, and treat late passes with caution.
- **One reviewer per result.** Labels in `labels/labels.jsonl` are one blinded AI reviewer per result, plus a human on
  20 results of Study 2 (agreement with the AI reviewers: 17 of 20 verdicts).
- **External images.** Sites are scored offline from their build; images hosted elsewhere may not load, which does not
  affect the checks but can affect screenshots.

Data: `experiments/study-3/checker-v10/pass-round-vs-review.json`.
