#!/bin/bash
# Stop the UNSOLVABLE window watcher.
DIR="$(cd "$(dirname "$0")" && pwd)"
if [ -f "$DIR/watcher.pid" ]; then
  pid="$(cat "$DIR/watcher.pid")"
  if kill -0 "$pid" 2>/dev/null; then
    kill "$pid" && echo "watcher $pid stopped"
  else
    echo "watcher pid $pid not running"
  fi
  rm -f "$DIR/watcher.pid"
else
  echo "no watcher.pid; nothing to stop"
fi
