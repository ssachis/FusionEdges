#!/bin/zsh -l
# Study 1 with 3 workers at once. Each worker runs every 3rd task (1,4,7.. / 2,5,8.. / 3,6,9..) with its own key,
# writes its own progress file, and stops by itself at that key's quota. Double-click again to resume.
# Keys: put GEMINI_API_KEY_1, GEMINI_API_KEY_2, GEMINI_API_KEY_3 in ~/.zshrc (missing ones fall back to GEMINI_API_KEY).
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
mkdir -p experiments/logs
STAMP=$(date +%Y%m%d-%H%M%S)
N=3
for k in 1 2 3; do
  var="GEMINI_API_KEY_$k"; key="${(P)var:-${GEMINI_API_KEY:-}}"
  if [[ -z "$key" ]]; then echo "NO_KEY for worker $k: set $var (or GEMINI_API_KEY) in ~/.zshrc"; exit 1; fi
  LOG="experiments/logs/study-1-$STAMP-w$k.log"
  echo "worker $k -> $LOG"
  GEMINI_API_KEY="$key" FUSIONEDGES_SHARD="$k/$N" python3 -u -m fusionedges experiment experiments/study-1-navbar.json > "$LOG" 2>&1 &
  sleep 5   # stagger the starts
done
echo "\nRunning 3 workers. Follow one with: tail -f experiments/logs/study-1-$STAMP-w1.log"
wait
python3 -u -m fusionedges metrics 2>&1 | tail -15
python3 -u -m fusionedges evidence 2>&1 | tail -3
for k in 1 2 3; do
  L="experiments/logs/study-1-$STAMP-w$k.log"
  if tail -25 "$L" | grep -q "QUOTA REACHED"; then echo "worker $k: stopped at quota (resume tomorrow)"; else echo "worker $k: finished its tasks"; fi
done
