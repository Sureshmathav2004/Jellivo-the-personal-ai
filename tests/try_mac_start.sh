#!/bin/bash
# Setup.command and Start.command as you would click them. Then: does it answer, is its window there, and does it end with its app?
cd "$(dirname "$0")/.." || exit 1
bash Setup.command || exit 1
codesign --verify --strict Jellivo.app || echo "the app isn't signed"
bash Start.command || exit 1
for _ in $(seq 60); do curl -sf -o /dev/null http://127.0.0.1:8787/ && break; sleep 1; done
curl -sf -o /dev/null http://127.0.0.1:8787/ || { echo "it doesn't answer"; cat data/log.txt; exit 1; }
sleep 15
mkdir -p pictures; screencapture -x pictures/started.png
cat data/log.txt
grep -q "is running" data/log.txt || exit 1
pgrep -f "user-data-dir=$PWD/data/window" >/dev/null || { echo "its window didn't open"; exit 1; }
osascript -e 'tell application id "com.jellivo.app" to quit'
sleep 8
! pgrep -f "$PWD/.venv/bin/python hidden.pyw" || { echo "it goes on after its app has quit"; exit 1; }
echo "started and ended"
