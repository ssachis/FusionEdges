#!/bin/zsh -l
# Study 3: finish the missing runs with whichever keys still have quota. Worker 2's tasks run on key 1 and worker 3's
# leftovers on key 3 (the key changes nothing in a run: same model, same frozen code). Safe to double-click again.
source ~/.zshrc 2>/dev/null
[[ -f ~/.fusionedges-keys ]] && source ~/.fusionedges-keys
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
mkdir -p experiments/logs
STAMP=$(date +%Y%m%d-%H%M%S)
python3 experiments/clean_node_modules.py --quiet
( while sleep 600; do python3 experiments/clean_node_modules.py --quiet > /dev/null 2>&1; done ) &
CLEANER=$!
GEMINI_API_KEY="${GEMINI_API_KEY_1}" FUSIONEDGES_SHARD="2/3" python3 -u -m fusionedges experiment experiments/study-3-fresh.json > "experiments/logs/study-3-$STAMP-finish-w2-key1.log" 2>&1 &
P1=$!
sleep 20   # let worker 2 clone its first repo before worker 3 starts (avoids two clones of one repo at once)
GEMINI_API_KEY="${GEMINI_API_KEY_3}" FUSIONEDGES_SHARD="3/3" python3 -u -m fusionedges experiment experiments/study-3-fresh.json > "experiments/logs/study-3-$STAMP-finish-w3-key3.log" 2>&1 &
P2=$!
echo "Finishing Study 3: worker 2's tasks on key 1, worker 3's leftover on key 3."
echo "  tail -f experiments/logs/study-3-$STAMP-finish-w2-key1.log"
wait $P1 $P2
kill $CLEANER 2>/dev/null
python3 -u experiments/study3_analyze.py --partial 2>&1 | tail -25
