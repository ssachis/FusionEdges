#!/bin/zsh -l
# Study 1: double-click once a day. Runs the frozen 120 runs in their fixed order, resuming where it stopped.
# It stops by itself when the day's free Gemini quota is used up; quota-hit runs are redone later and their tokens count.
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
mkdir -p experiments/logs
LOG="experiments/logs/study-1-$(date +%Y%m%d-%H%M%S).log"
echo "FusionEdges Study 1. Log: $LOG"
if ! python3 -m fusionedges providers | grep -q '^ON   gemini'; then
  echo "NO_KEY: GEMINI_API_KEY is not visible here. Add 'export GEMINI_API_KEY=...' to ~/.zshrc and double-click again." | tee -a "$LOG"; exit 1
fi
python3 -u -m fusionedges experiment experiments/study-1-navbar.json 2>&1 | tee -a "$LOG"
python3 -u -m fusionedges metrics 2>&1 | tail -15 | tee -a "$LOG"
python3 -u -m fusionedges evidence 2>&1 | tail -3 | tee -a "$LOG"
if tail -25 "$LOG" | grep -q "QUOTA REACHED"; then echo "\nStopped for today (quota). Double-click again tomorrow." | tee -a "$LOG"; else echo "\nDONE for now." | tee -a "$LOG"; fi
