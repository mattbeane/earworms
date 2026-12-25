#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:$PATH"
URL="http://127.0.0.1:${EARWORMS_PORT:-4177}"
is_running() {
  curl -fsS --max-time 1 "$URL/api/revision" 2>/dev/null | grep -Eq '^"[0-9a-f]{64}"$'
}
open_score() {
  open -a 'Google Chrome' "$URL" 2>/dev/null || open "$URL"
}
if is_running; then
  open_score
  exit 0
fi
if ! command -v uv >/dev/null || ! command -v ffmpeg >/dev/null; then
  echo "Install uv and FFmpeg before launching Earworms. See README.md."
  exit 1
fi
uv sync --frozen --no-dev --inexact
.venv/bin/python server.py &
pid=$!
trap 'kill "$pid" 2>/dev/null || true' EXIT
for ((i=0; i<150; i++)); do
  kill -0 "$pid" 2>/dev/null || exit 1
  if is_running; then
    open_score
    echo "Keep this window open while recording. Press Control-C to quit."
    wait "$pid"
    exit 0
  fi
  sleep 0.2
done
echo "The score did not open. See server output above."
exit 1
