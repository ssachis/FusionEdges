#!/bin/zsh -l
# Study 4 task finder (no AI, no tokens, about 30-90 minutes): searches GitHub for 10 fresh React hosts that build and render and 10 fresh
# Next.js donors (repos pushed Dec 2-6), recording every candidate and rejection in experiments/study-4/
# Resumable: double-click again if it stops. Needs ~10 GB free disk for the builds in /tmp/fe-study4.
source ~/.zshrc 2>/dev/null   # Gemini keys (GEMINI_API_KEY_1..3 / GEMINI_API_KEY) live there
[[ -f ~/.fusionedges-keys ]] && source ~/.fusionedges-keys   # private key file (chmod 600), never in the repo
cd "$(dirname "$0")/.."
export FUSIONEDGES_HOME="$PWD"
mkdir -p experiments/logs
LOG="experiments/logs/study-4-tasks-$(date +%Y%m%d-%H%M%S).log"
python3 -u experiments/study4_make_tasks.py 2>&1 | tee "$LOG"
echo "\nLog: $LOG"
