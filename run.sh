#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")"

err() { echo "ERROR: $*" >&2; exit 1; }

command -v npm >/dev/null 2>&1 || err "npm not found on PATH. Install Node.js 20+ first."

# Pick a working python; on Windows Git Bash, `python3` can be a Store stub
PY=""
for c in python3 python py; do
  if command -v "$c" >/dev/null 2>&1 && "$c" -c 'import sys' >/dev/null 2>&1; then PY="$c"; break; fi
done
[ -n "$PY" ] || err "No working Python found on PATH. Install Python 3.12+ first."

# Create venv if neither layout exists (POSIX bin/ or Windows Scripts/)
if [ ! -x .venv/bin/python ] && [ ! -f .venv/Scripts/python.exe ]; then
  echo "Creating Python virtual environment..."
  "$PY" -m venv .venv || err "Failed to create .venv"
fi
VENV_PY=".venv/bin/python"
[ -x "$VENV_PY" ] || VENV_PY=".venv/Scripts/python.exe"
[ -f "$VENV_PY" ] || err ".venv exists but contains no usable python"

echo "Installing backend dependencies..."
"$VENV_PY" -m pip install -q -r backend/requirements.txt

if [ ! -d frontend/node_modules ]; then
  echo "Installing frontend dependencies..."
  npm --prefix frontend install
fi

(cd backend && exec "../$VENV_PY" -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload) &
API_PID=$!
(cd frontend && exec npm run dev) &
UI_PID=$!

echo "SupportSphere starting: http://localhost:5173 (API docs: http://localhost:8000/docs)"
(
  sleep 5
  if command -v xdg-open >/dev/null 2>&1; then xdg-open http://localhost:5173 >/dev/null 2>&1
  elif command -v open >/dev/null 2>&1; then open http://localhost:5173 >/dev/null 2>&1
  elif command -v start >/dev/null 2>&1; then start "" http://localhost:5173 >/dev/null 2>&1; fi
) &

trap 'kill $API_PID $UI_PID 2>/dev/null || true' EXIT INT TERM
wait
