#!/bin/zsh -l
# Study 4 smoke test (about 5 minutes, a few AI requests): ONE fresh task with the hidden-checks loop (exercises the new arm), outside the study.
# Checks the loop and the frozen scorer end to end on this Mac before spending the quota. Its run is named "smoke-study4" and
# never counts as evidence. Run AFTER run-study3-tasks.command and BEFORE freezing.
source ~/.zshrc 2>/dev/null   # Gemini keys (GEMINI_API_KEY_1..3 / GEMINI_API_KEY) live there
[[ -f ~/.fusionedges-keys ]] && source ~/.fusionedges-keys   # private key file (chmod 600), never in the repo
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
if [[ -z "${GEMINI_API_KEY:-${GEMINI_API_KEY_1:-}}" ]]; then echo "NO_KEY: set GEMINI_API_KEY in ~/.zshrc"; exit 1; fi
export GEMINI_API_KEY="${GEMINI_API_KEY:-$GEMINI_API_KEY_1}"
mkdir -p experiments/logs
LOG="experiments/logs/study-4-smoke-$(date +%Y%m%d-%H%M%S).log"
python3 -u - <<'PY' 2>&1 | tee "$LOG"
import json, os
from pathlib import Path
spec = json.loads(Path("experiments/study-4-fresh.json").read_text())
os.environ.update(spec["env"])
os.environ["FUSIONEDGES_LOOP_ROUNDS"] = "4"          # smaller than the study: this only checks the plumbing
t = spec["tasks"][0]
from fusionedges.pipeline import run
rec = run({"mode": "prompt", "edit": "loop-hidden", "source": t["source"], "donor": t["donor"], "add_component": True,
           "component": t["component"], "prompt": t["prompt"], "build": True, "auto_compare": False,
           "experiment": "smoke-study4", "acceptance": t.get("acceptance"), "source_setup": t.get("source_setup"),
           "constraints": t.get("constraints"), "component_inputs": t.get("component_inputs")}, log=print)
lp = (rec.get("agent") or {}).get("loop") or {}
a = rec.get("agent") or {}
print("\n================ SMOKE RESULT ================")
print("rounds:", [(r["round"], r.get("attempt"), "PASS" if r["pass"] else ",".join(r["failures"])) for r in lp.get("rounds", [])])
print("final checks:", rec["checks"]["outcome"], rec["checks"]["score"], "| AI requests:", a.get("api_calls"),
      "| tokens:", (a.get("input_tokens") or 0) + (a.get("output_tokens") or 0))
err = a.get("error") or a.get("repair_error")
print("AI error:", err[:300] if err else "none")
print("SMOKE OK: the loop ran end to end." if lp.get("rounds") and not err else "SMOKE PROBLEM: see the log above.")
print("run folder:", rec["folder"])
PY
echo "\nLog: $LOG"
