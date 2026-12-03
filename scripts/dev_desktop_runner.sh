#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
DESKTOP_DIR="${PROJECT_DIR}/ahub-desktop"
VITE_PORT="3101"
BACKEND_PORT="18000"
VITE_URL="http://127.0.0.1:${VITE_PORT}"

echo "=== [1/3] Ensuring clean ports ==="
for port in "${VITE_PORT}" "${BACKEND_PORT}"; do
  pids=$(lsof -tiTCP:"${port}" -sTCP:LISTEN 2>/dev/null || true)
  if [[ -n "${pids}" ]]; then
    kill -9 ${pids} 2>/dev/null || true
    sleep 0.3
  fi
done

if [[ -f "${PROJECT_DIR}/.env" ]]; then
  set -a
  source "${PROJECT_DIR}/.env"
  set +a
fi
mkdir -p "${PROJECT_DIR}/.eden-dev/user-data"

cleanup() {
  if [[ -n "${VITE_PID:-}" ]] && kill -0 "${VITE_PID}" 2>/dev/null; then
    kill "${VITE_PID}" 2>/dev/null || true
    wait "${VITE_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

echo "=== [2/3] Starting Vite frontend on port ${VITE_PORT} ==="
EDEN_DEV_FRONTEND_PORT="${VITE_PORT}" EDEN_DEV_BACKEND_PORT="${BACKEND_PORT}" VITE_DEV_BACKEND_PORT="${BACKEND_PORT}" \
  npm --prefix "${PROJECT_DIR}/ahub/frontend" run dev -- --host 127.0.0.1 --port "${VITE_PORT}" --strictPort --force &
VITE_PID=$!

for _ in $(seq 1 100); do
  if curl -fsS "${VITE_URL}/" >/dev/null 2>&1; then
    echo "✓ Vite frontend is ready at ${VITE_URL}"
    break
  fi
  if ! kill -0 "${VITE_PID}" 2>/dev/null; then
    echo "Error: Vite failed to start." >&2
    exit 1
  fi
  sleep 0.1
done

echo "=== [3/3] Launching Eden Desktop (Electron) with owned Python backend on port ${BACKEND_PORT} ==="
cd "${DESKTOP_DIR}"
unset ELECTRON_RUN_AS_NODE || true
export ELECTRON_DISABLE_SECURITY_WARNINGS=true
export AHUB_PYTHON="/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
export AHUB_DESKTOP_DB_PATH="${PROJECT_DIR}/.eden-dev/ahub-dev.db"
export EDEN_USER_DATA_DIR="${PROJECT_DIR}/.eden-dev/user-data"
export AHUB_AUTH_REQUIRED="${AHUB_AUTH_REQUIRED:-false}"
export PYTHONPATH="${PROJECT_DIR}${PYTHONPATH:+:${PYTHONPATH}}"
export EDEN_DEV_BACKEND_PORT="${BACKEND_PORT}"
export EDEN_DEV_SERVER_URL="${VITE_URL}"

exec npm run start
