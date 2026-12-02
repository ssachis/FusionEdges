# Host-style check (Dec 2): rejected as a gate

**Question.** Most of Study 3's remaining false passes looked like the donor but had restyled the host page (donor CSS
leaking). Can a CSS-level comparison with the original host catch that?

**Rule, fixed before evaluation.** The browser probe records the page font and background and each visible host
heading (h1-h3 outside the navbar: font, size, weight, colour). Fail when, compared with the original site (25 hosts
re-rendered Dec 2; 1 failed to build), the page font or background changes, or at least 2 headings (or the only
matched one) change font, size by >15%, weight by >=200, or colour by >60/255 on a channel.

| Data | v11 precision / recall | v11 + host-style | Working results removed |
| --- | --- | --- | --- |
| Study 3 (test) | 0.66 / 0.55 | 0.70 / 0.55 | 0 (2 false passes removed) |
| Study 2 (dev) | 0.85 / 0.63 | 0.85 / 0.50 | 6 |

Rejected: it must help on both studies. It flags 8 Study 2 results reviewers judged working. The CSS did change, but
not in ways people see in a screenshot: one plain sans font for another (Arial -> system-ui), the body background
going white while an inner container keeps the page dark, or a dark-mode switch reviewers accepted.

**Lesson.** CSS-level differences are not perceived differences. The next version should compare screenshots of the
host's own region before and after (a perceptual measure) rather than computed styles. The probe still records the
page look; `FUSIONEDGES_HOST_STYLE_CHECK=1` turns the check back on for experiments.
