#!/bin/zsh -l
# Study 4 with 3 workers at once (same as Study 1): each worker runs every 3rd task with its own key, writes its own
# progress file, and stops by itself at that key's quota. Double-click again to resume; finished runs are skipped.
# Keys: GEMINI_API_KEY_1, GEMINI_API_KEY_2, GEMINI_API_KEY_3 in ~/.zshrc (missing ones fall back to GEMINI_API_KEY).
# First: run-study4-tasks.command, run-study4-smoke.command, then python3 experiments/study4_make_tasks.py --freeze
source ~/.zshrc 2>/dev/null   # Gemini keys (GEMINI_API_KEY_1..3 / GEMINI_API_KEY) live there
[[ -f ~/.fusionedges-keys ]] && source ~/.fusionedges-keys   # private key file (chmod 600), never in the repo
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
if ! grep -q '"status": "frozen"' experiments/study-4-fresh.json 2>/dev/null; then echo "Study 4 is not frozen yet: run python3 experiments/study4_make_tasks.py --freeze first."; exit 1; fi
mkdir -p experiments/logs
STAMP=$(date +%Y%m%d-%H%M%S)
# disk: every run installs node_modules (the parallel arm 3x). Clear finished runs' installs now and every 10 minutes.
python3 experiments/clean_node_modules.py --quiet
FREE_GB=$(df -g . | awk 'NR==2 {print $4}')
if (( FREE_GB < 25 )); then echo "Only ${FREE_GB} GB free. Free at least 25 GB before running Study 4."; exit 1; fi
( while sleep 600; do python3 experiments/clean_node_modules.py --quiet > /dev/null 2>&1; done ) &
CLEANER=$!
N=3
PIDS=()
for k in 1 2 3; do
  var="GEMINI_API_KEY_$k"; key="${(P)var:-${GEMINI_API_KEY:-}}"
  if [[ -z "$key" ]]; then echo "NO_KEY for worker $k: set $var (or GEMINI_API_KEY) in ~/.zshrc"; kill $CLEANER; exit 1; fi
  LOG="experiments/logs/study-4-$STAMP-w$k.log"
  echo "worker $k -> $LOG"
  GEMINI_API_KEY="$key" FUSIONEDGES_SHARD="$k/$N" python3 -u -m fusionedges experiment experiments/study-4-fresh.json > "$LOG" 2>&1 &
  PIDS+=($!)
  sleep 5   # stagger the starts
done
echo "\nRunning 3 workers, each on its own pairs (one agent per pair). Follow one with:"
echo "  tail -f experiments/logs/study-4-$STAMP-w1.log"
wait $PIDS
kill $CLEANER 2>/dev/null
python3 experiments/clean_node_modules.py --quiet
python3 -u -m fusionedges metrics 2>&1 | tail -15
echo "(Study 4 analysis: experiments/study4_analyze.py, to be added before the runs finish)"
for k in 1 2 3; do
  L="experiments/logs/study-4-$STAMP-w$k.log"
  if grep -q "^Traceback" "$L"; then echo "worker $k: CRASHED, see the end of $L"
  elif tail -25 "$L" | grep -q "QUOTA REACHED"; then if tail -40 "$L" | grep -qiE "429|exceeded your current quota|resource.?exhausted"; then echo "worker $k: daily quota used up (double-click again after midnight Pacific)"; else echo "worker $k: Gemini overloaded (503); double-click again in ~15 minutes"; fi
  elif tail -25 "$L" | grep -q "All .* runs done"; then echo "worker $k: all done"
  else echo "worker $k: stopped before finishing, see the end of $L"; fi
done
