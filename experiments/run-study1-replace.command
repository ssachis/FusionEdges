#!/bin/zsh
# Study 1: replace hosts that failed the readiness check (no AI, no tokens), then re-check every host.
set -uo pipefail
cd "$(dirname "$0")/.."
mkdir -p experiments/logs
LOG="experiments/logs/study-1-replace-$(date +%Y%m%d-%H%M%S).log"
python3 -u experiments/study1_replace.py experiments/study-1-navbar.json 2>&1 | tee "$LOG" || { echo "\nReplacement stopped; see $LOG"; exit 1; }
python3 -u experiments/study1_ready.py experiments/study-1-navbar.json 2>&1 | tee -a "$LOG"
echo "\nDone. Swaps: experiments/study-1/replacements.json  Readiness: experiments/study-1/readiness.json  (log: $LOG)"
