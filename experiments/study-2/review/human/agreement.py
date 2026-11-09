"""Compare your blinded ratings (human-ratings.json) with the AI reviewers and the checker.

    python3 experiments/study-2/review/human/agreement.py [path/to/human-ratings.json]
Looks in this folder, then ~/Downloads, when no path is given.
"""
import json, sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
cands = [Path(sys.argv[1])] if len(sys.argv) > 1 else [HERE / "human-ratings.json", Path.home() / "Downloads/human-ratings.json"]
src = next((c for c in cands if c.is_file()), None)
if not src:
    sys.exit("human-ratings.json not found; pass its path.")
human = {r["pair"]: r for r in json.loads(src.read_text())}
ai = {}
for f in sorted(HERE.parent.glob("out*.json")):
    ai.update({r["pair"]: r for r in json.loads(f.read_text())})
key = json.loads((HERE.parent / "key.json").read_text())
cat = json.loads((HERE / "selection-key.json").read_text())
strict = {r["run_id"]: r["strict_success"] for r in json.loads((HERE.parent.parent / "results.json").read_text())["runs_detail"]}

v_agree = v_n = b_agree = d_agree = d_n = 0
print(f"{'pair':5} {'category':28} {'res':4} {'arm':7} {'checker':8} {'AI verdict':11} {'you':10} {'donor AI/you'}")
for p, h in human.items():
    a = ai[p]
    for lab in "AB":
        arm, run = key[p][lab], key[p][f"{lab}_run"]
        v_n += 1; v_agree += h[lab]["verdict"] == a[lab]["verdict"]
        if a[lab]["donor_recognisable"] != "na":
            d_n += 1; d_agree += h[lab]["donor_recognisable"] == a[lab]["donor_recognisable"]
        print(f"{p:5} {cat[p]:28} {lab:4} {arm:7} {'pass' if strict.get(run) else 'fail':8} {a[lab]['verdict']:11} "
              f"{h[lab]['verdict']:10} {a[lab]['donor_recognisable']}/{h[lab]['donor_recognisable']}")
    b_agree += h["better"] == a["better"]
n = len(human)
print(f"\nVerdict agreement with the AI: {v_agree}/{v_n} results ({v_agree / v_n:.0%})")
print(f"'Looks like the donor' agreement: {d_agree}/{d_n}")
print(f"'Which is better' agreement: {b_agree}/{n} pairs")
hp = [(p, lab) for p in human for lab in "AB" if strict.get(key[p][f"{lab}_run"])]
print(f"Checker passes you called 'works': {sum(human[p][lab]['verdict'] == 'works' for p, lab in hp)}/{len(hp)}")
print("\nRule of thumb: 8+ of 10 on 'better' and most verdicts matching -> the AI review is usable as evidence.")
