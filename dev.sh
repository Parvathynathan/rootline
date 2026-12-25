#!/usr/bin/env bash
# Runs the whole demonstration on this machine: simulator, platform and edge gateway.
# First run installs dependencies. Data lives in backend/.data (SQLite). Ctrl+C stops everything.
#   ./dev.sh            start            PORT=8080 ./dev.sh   use another port
#   ./dev.sh --reset    delete the demonstration data first
set -euo pipefail
cd "$(dirname "$0")"
PORT=${PORT:-8000}
PY=${PYTHON:-python3}
[ "${1:-}" = "--reset" ] && rm -rf backend/.data
[ -x .venv/bin/python ] || { "$PY" -m venv .venv; .venv/bin/pip install -q -r backend/requirements-dev.txt; }
[ -f frontend/dist/index.html ] || (cd frontend && npm ci && npm run build)
export ROOTLINE_DEMO_MODE=true ROOTLINE_SIMULATOR_CONTROL_URL=${ROOTLINE_SIMULATOR_CONTROL_URL:-http://127.0.0.1:${SIM_CONTROL_PORT:-9100}} GATEWAY_URL=http://127.0.0.1:$PORT
cd backend
BIN=../.venv/bin
PIDS=()
trap 'kill "${PIDS[@]}" 2>/dev/null || true; wait 2>/dev/null || true' EXIT
$BIN/python -m simulator.plant & PIDS+=($!)
$BIN/alembic upgrade head
$BIN/python -m app.seed demo
$BIN/uvicorn app.main:app --port "$PORT" --log-level warning --timeout-graceful-shutdown 3 & PIDS+=($!)
until curl -sf "http://127.0.0.1:$PORT/api/meta" >/dev/null; do kill -0 "${PIDS[1]}" || exit 1; sleep 0.5; done
$BIN/python -m edge.gateway "${ROOTLINE_DATA_DIR:-.data}/demo-gateway.json" & PIDS+=($!)
echo; echo "Ready: http://localhost:$PORT   Sign in with any demonstration account on the sign-in page."
wait -n
