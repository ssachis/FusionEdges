#!/bin/zsh -l
# Study 2 smoke test (about 5 minutes, a few AI requests): ONE task with the feedback loop, outside the study.
# Checks, before spending the quota, that the loop runs end to end on this Mac and that Gemini accepts the
# screenshots. Its run is named "smoke-study2" and never counts as evidence.
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
if [[ -z "${GEMINI_API_KEY:-${GEMINI_API_KEY_1:-}}" ]]; then echo "NO_KEY: set GEMINI_API_KEY in ~/.zshrc"; exit 1; fi
export GEMINI_API_KEY="${GEMINI_API_KEY:-$GEMINI_API_KEY_1}"
mkdir -p experiments/logs
LOG="experiments/logs/study-2-smoke-$(date +%Y%m%d-%H%M%S).log"
python3 -u - <<'PY' 2>&1 | tee "$LOG"
import json, os
from pathlib import Path
spec = json.loads(Path("experiments/study-2-final.json").read_text())
os.environ.update(spec["env"])
os.environ["FUSIONEDGES_LOOP_ROUNDS"] = "3"          # smaller than the study: this only checks the plumbing
t = spec["tasks"][0]
from fusionedges.pipeline import run
rec = run({"mode": "prompt", "edit": "loop", "source": t["source"], "donor": t["donor"], "add_component": True,
           "component": t["component"], "prompt": t["prompt"], "build": True, "auto_compare": False,
           "experiment": "smoke-study2", "acceptance": t.get("acceptance"), "source_setup": t.get("source_setup"),
           "constraints": t.get("constraints"), "component_inputs": t.get("component_inputs")}, log=print)
lp = (rec.get("agent") or {}).get("loop") or {}
a = rec.get("agent") or {}
print("\n================ SMOKE RESULT ================")
print("rounds:", [(r["round"], "PASS" if r["pass"] else ",".join(r["failures"])) for r in lp.get("rounds", [])])
print("final checks:", rec["checks"]["outcome"], rec["checks"]["score"], "| AI requests:", a.get("api_calls"),
      "| tokens:", (a.get("input_tokens") or 0) + (a.get("output_tokens") or 0))
err = a.get("error") or a.get("repair_error")
print("AI error:", err[:300] if err else "none")
print("SMOKE OK: the loop ran end to end." if lp.get("rounds") and not err else "SMOKE PROBLEM: see the log above.")
print("run folder:", rec["folder"])
PY
echo "\nLog: $LOG"
