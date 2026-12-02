# Donor-resemblance rule (Dec 2): negative result

**Question.** The task asks agents to keep "the donor navbar's own logo, links and styling". Do checker passes that
reviewers reject fail because the navbar does not look like the donor's?

**Rule, fixed before evaluation** (`fusionedges/resemblance.py`): collect the donor navbar's labels (JSX text and
label/name/title/text values in its component and the local files it imports); fail when the donor has at least 3
labels and fewer than half are visible in the transferred navbar at 1280 px.

**Result** (blinded review as reference; added on top of checker v10):

| Data | v10 precision / recall | v10 + rule | Working results it removed |
| --- | --- | --- | --- |
| Study 2 (dev) | 0.85 / 0.63 | 1.00 / 0.44 | 9 |
| Study 3 (test) | 0.60 / 0.55 | 0.50 / 0.32 | 9 |

Not adopted: it removes too many working results. The signal is real (share of donor labels visible: 0.11-0.14 for
results rated "not recognisable", 0.42-0.66 for "recognisable"), but the extracted labels are noisy (screen-reader
text, translations, unrelated imported data) and a working navbar can hide labels behind a menu.

**Why it was the wrong target.** 12 of Study 3's 14 remaining false passes under v10 were rated *donor recognisable:
yes*. Reviewers rejected them for host pages restyled by leaked donor CSS, responsive classes not applied (desktop
showing the mobile menu), missing padding or wrapping links, and dark-on-dark text. The next checks target those.

Files: `eval_resemblance.py`, `resemblance-study{2,3}.json` (per result: labels found, recall, review verdict).
