#!/bin/zsh -l
# Re-render the original host sites of all 50 benchmark tasks with the current browser probe (no AI, ~15-20 min).
# Records how each untouched host looks (fonts, heading sizes and colours, background), so the checker can tell when a
# transfer restyled the host page. Results are cached in examples/.browser/*-b12.json. Resumable.
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD" FUSIONEDGES_BROWSER=1
mkdir -p experiments/logs
LOG="experiments/logs/bench-host-baselines-$(date +%Y%m%d-%H%M%S).log"
python3 -u - <<'EOF' 2>&1 | tee "$LOG"
import json
from fusionedges import browser
from fusionedges.repos import fetch
hosts = sorted({json.loads(l)["host"] for l in open("bench/tasks.jsonl") if l.strip()})
ok = 0
for i, url in enumerate(hosts, 1):
    print(f"[{i}/{len(hosts)}] {url.split('github.com/')[1][:70]}", flush=True)
    try:
        b = browser.baseline(fetch(url, lambda m: None).public(), "navbar", print)
        good = bool(b and not b.get("skipped") and (b["viewports"]["desktop"].get("page_look") or {}).get("body"))
        ok += good
        print("    ok" if good else "    FAILED (no result)", flush=True)
    except Exception as e:   # noqa: BLE001
        print("    FAILED", e, flush=True)
print(f"\n{ok}/{len(hosts)} host baselines recorded")
EOF
echo "\nLog: $LOG"
