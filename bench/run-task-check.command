#!/bin/zsh -l
# NavTransfer-Bench task check (no AI, no tokens, ~1-2 hours): runs a do-nothing agent on all 50 tasks.
# Confirms every host still downloads at its pinned commit, the donor file still matches its checksum, the unchanged
# host builds and opens in the browser, and the scorer gives 0% when nothing was transferred. Resumable: run it again.
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD" FUSIONEDGES_BROWSER=1
mkdir -p bench/runs experiments/logs
LOG="experiments/logs/bench-task-check-$(date +%Y%m%d-%H%M%S).log"
python3 -u -m fusionedges.bench run --agent true --split all --out bench/runs/do-nothing 2>&1 | tee "$LOG"
python3 - <<'EOF' | tee -a "$LOG"
import json, collections
rows = [json.loads(l) for l in open("bench/runs/do-nothing/results.jsonl")]
print(f"\n{len(rows)} tasks checked; passes (should be 0): {sum(r['pass'] for r in rows)}")
bad = [r for r in rows if r.get("error") or r.get("build_ok") is not True]
print(f"tasks that did not download or build (should be 0): {len(bad)}")
for r in bad:
    print("   ", r["task"], r.get("error") or [f["value"][:120] for f in r.get("failures", [])][:1])
print("failing checks on the unchanged hosts:", dict(collections.Counter(f["key"] for r in rows for f in r.get("failures", []))))
EOF
echo "\nLog: $LOG"
