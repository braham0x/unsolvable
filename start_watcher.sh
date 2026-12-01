#!/bin/bash
# Start the UNSOLVABLE window watcher (monitor mode).
# Polls GET /api/window every 30s; on an open window runs the full attempt
# flow and, with AUTO_MINT=true in config.json, mints on a lottery win.
# State: state.json (durable, survives restarts). Logs: logs/runner-*.log.
# Stop: ./stop_watcher.sh  (or kill the PID in watcher.pid)
set -e
DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"
# Kill any stray runner first: pid-file checks alone can leave duplicates
# when two starters race (seen 2026-11-15: two monitor processes alive).
pkill -f "runner.py --monitor" 2>/dev/null || true
sleep 1
if [ -f watcher.pid ] && kill -0 "$(cat watcher.pid)" 2>/dev/null; then
  echo "watcher already running, pid $(cat watcher.pid)"
  exit 0
fi
nohup "$DIR/.venv/bin/python" "$DIR/runner.py" --monitor \
  >> "$DIR/logs/watcher.out" 2>&1 &
echo $! > watcher.pid
sleep 2
if kill -0 "$(cat watcher.pid)" 2>/dev/null; then
  echo "watcher started, pid $(cat watcher.pid)"
else
  echo "watcher FAILED to start; see logs/watcher.out"
  exit 1
fi
