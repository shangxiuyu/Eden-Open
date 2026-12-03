#!/bin/bash
# Ahub canonical startup script (local dev default, public requires explicit opt-in).
# Usage: ./start_ahub.sh [--public] [port]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

LOCK_DIR="${SCRIPT_DIR}/.ahub_server.lock"
LOCK_ACQUIRED=false
PORT="${AHUB_PORT:-8000}"
HOST="${AHUB_HOST:-127.0.0.1}"
PUBLIC_MODE="${AHUB_PUBLIC_MODE:-false}"

# Parse optional CLI flags: --public [PORT]
if [ "$#" -ge 1 ] && [ "$1" = "--public" ]; then
  PUBLIC_MODE=true
  shift || true
fi
if [ "$#" -ge 1 ]; then
  PORT="$1"
fi

export AHUB_BIND_HOST="$HOST"
if [ "$PUBLIC_MODE" = "true" ]; then
  export AHUB_RUNTIME_MODE=hosted
elif [ -z "${AHUB_RUNTIME_MODE:-}" ]; then
  export AHUB_RUNTIME_MODE=local
fi

# Load project .env if present. The Python launcher performs the authoritative
# mode, bind, authentication, CORS and database validation.
if [ -f "${SCRIPT_DIR}/.env" ]; then
  set -a
  # shellcheck source=/dev/null
  source "${SCRIPT_DIR}/.env"
  set +a
  if [ "$PUBLIC_MODE" = "true" ]; then
    export AHUB_RUNTIME_MODE=hosted
  fi
  export AHUB_BIND_HOST="$HOST"
fi

if [ "${AHUB_RUNTIME_MODE}" = "local" ] && [ -z "${AHUB_AUTH_REQUIRED:-}" ]; then
  export AHUB_AUTH_REQUIRED=false
fi

acquire_lock() {
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    LOCK_ACQUIRED=true
    trap cleanup_lock EXIT
    echo "$$" > "${LOCK_DIR}/pid"
    return 0
  fi
  local old_pid
  old_pid=$(cat "${LOCK_DIR}/pid" 2>/dev/null || echo "unknown")
  if [ "$old_pid" != "unknown" ] && kill -0 "$old_pid" 2>/dev/null; then
    echo "Another Ahub server startup is already in progress (PID: ${old_pid})."
    return 1
  fi
  # Stale lock from a crashed run; clean it up and acquire.
  echo "Removing stale lock from PID ${old_pid}."
  rm -rf "$LOCK_DIR" || true
  if mkdir "$LOCK_DIR" 2>/dev/null; then
    LOCK_ACQUIRED=true
    trap cleanup_lock EXIT
    echo "$$" > "${LOCK_DIR}/pid"
    return 0
  fi
  echo "Error: Unable to acquire startup lock."
  return 1
}

cleanup_lock() {
  if [ "$LOCK_ACQUIRED" = true ]; then
    rm -rf "$LOCK_DIR" || true
  fi
}

find_python() {
  if [ -n "${AHUB_PYTHON:-}" ]; then
    echo "$AHUB_PYTHON"
    return 0
  fi
  # On macOS, prefer Homebrew Python over the python.org installer, which can be
  # blocked by macOS firewall/entitlements from binding sockets (EPERM).
  if [ "$(uname -s)" = "Darwin" ]; then
    for p in /opt/homebrew/bin/python3 /usr/local/bin/python3; do
      if [ -x "$p" ] && "$p" -c "import ahub" >/dev/null 2>&1; then
        echo "$p"
        return 0
      fi
    done
  fi
  echo "python3"
}

kill_stale_listeners() {
  local pids
  pids=$(lsof -ti tcp:"${PORT}" -sTCP:LISTEN 2>/dev/null || true)
  if [ -n "$pids" ]; then
    echo "Stopping stale listener(s) on port ${PORT}: ${pids}"
    echo "$pids" | xargs kill -TERM 2>/dev/null || true
    sleep 1
    echo "$pids" | xargs kill -KILL 2>/dev/null || true
  fi
}

kill_ahub_processes() {
  local pids
  pids=$(pgrep -f "ahub.server:app" 2>/dev/null || true)
  if [ -n "$pids" ]; then
    echo "Stopping other ahub.server processes: ${pids}"
    echo "$pids" | xargs kill -TERM 2>/dev/null || true
    sleep 1
  fi
}

wait_for_port_free() {
  local max_wait=10
  for i in $(seq 1 $max_wait); do
    if ! lsof -ti tcp:"${PORT}" -sTCP:LISTEN >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  echo "Error: Port ${PORT} is still occupied after ${max_wait}s."
  return 1
}

health_check() {
  local url="http://${HOST}:${PORT}/docs"
  local max_wait=15
  for i in $(seq 1 $max_wait); do
    if curl -fsS "$url" >/dev/null 2>&1; then
      return 0
    fi
    sleep 1
  done
  return 1
}

acquire_lock
kill_stale_listeners
kill_ahub_processes
wait_for_port_free

export PYTHONUNBUFFERED=1

PYTHON=$(find_python)
echo "Starting Ahub server..."
echo "  Host:   ${HOST}"
echo "  Port:   ${PORT}"
echo "  Mode:   ${AHUB_RUNTIME_MODE}"
echo "  Python: ${PYTHON}"

if [ "${AHUB_RUNTIME_MODE}" = "local" ]; then
  echo "Preparing local database migration..."
  "$PYTHON" -m ahub.cli db prepare-local
fi

nohup "$PYTHON" -m ahub.cli web --host "$HOST" --port "$PORT" > ahub_server.log 2>&1 &
SERVER_PID=$!
disown
echo "${SERVER_PID}" > .ahub_server.pid

echo -n "Waiting for backend to be ready"
if health_check; then
  echo ""
  echo "✓ Ahub server started successfully (PID: ${SERVER_PID})"
  echo "✓ Access at: http://${HOST}:${PORT}"
  echo "✓ Logs:     tail -f ahub_server.log"
else
  echo ""
  echo "✗ Failed to start server. Health check did not pass: http://${HOST}:${PORT}/docs"
  echo "Last log lines:"
  tail -n 80 ahub_server.log || true
  exit 1
fi
