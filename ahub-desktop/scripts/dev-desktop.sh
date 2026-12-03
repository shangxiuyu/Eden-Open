#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DESKTOP_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
PROJECT_DIR="$(cd "${DESKTOP_DIR}/.." && pwd)"
VITE_URL="http://127.0.0.1:3100"
DEV_PYTHON="${PROJECT_DIR}/.venv-build/bin/python"
if [[ ! -x "${DEV_PYTHON}" ]]; then
  if [[ -x "/Library/Frameworks/Python.framework/Versions/3.13/bin/python3" ]]; then
    DEV_PYTHON="/Library/Frameworks/Python.framework/Versions/3.13/bin/python3"
  elif command -v python3 >/dev/null 2>&1; then
    DEV_PYTHON="$(command -v python3)"
  fi
fi

if [[ -f "${PROJECT_DIR}/.env" ]]; then
  set -a
  # shellcheck source=/dev/null
  source "${PROJECT_DIR}/.env"
  set +a
fi

DEV_DATABASE_PATH="${AHUB_DESKTOP_DB_PATH:-${PROJECT_DIR}/ahub.db}"
DEV_USER_DATA_DIR="${EDEN_USER_DATA_DIR:-${PROJECT_DIR}/.eden-dev/user-data}"
DEV_AUTH_REQUIRED="${AHUB_AUTH_REQUIRED:-false}"
DEV_AUTH_SECRET="${AHUB_AUTH_SECRET:-$(openssl rand -hex 32)}"

mkdir -p "$(dirname "${DEV_DATABASE_PATH}")"
mkdir -p "${DEV_USER_DATA_DIR}"

cleanup() {
  if [[ -n "${VITE_PID:-}" ]] && kill -0 "${VITE_PID}" 2>/dev/null; then
    kill "${VITE_PID}" 2>/dev/null || true
    wait "${VITE_PID}" 2>/dev/null || true
  fi
}
trap cleanup EXIT INT TERM

if curl -fsS "${VITE_URL}/" >/dev/null 2>&1; then
  echo "Vite already running at ${VITE_URL}."
else
  VITE_ARGS=(--host 127.0.0.1 --strictPort --force)
  npm --prefix "${PROJECT_DIR}/ahub/frontend" run dev -- "${VITE_ARGS[@]}" &
  VITE_PID=$!

  for _ in $(seq 1 100); do
    if curl -fsS "${VITE_URL}/" >/dev/null 2>&1; then
      break
    fi
    if ! kill -0 "${VITE_PID}" 2>/dev/null; then
      echo "Vite failed to start." >&2
      exit 1
    fi
    sleep 0.1
  done

  if ! curl -fsS "${VITE_URL}/" >/dev/null 2>&1; then
    echo "Vite did not become ready at ${VITE_URL}." >&2
    exit 1
  fi
fi

cd "${DESKTOP_DIR}"
unset ELECTRON_RUN_AS_NODE || true
export ELECTRON_DISABLE_SECURITY_WARNINGS=true
if [[ -x "${DEV_PYTHON}" ]]; then
  AHUB_PYTHON="${DEV_PYTHON}" AHUB_DESKTOP_DB_PATH="${DEV_DATABASE_PATH}" EDEN_USER_DATA_DIR="${DEV_USER_DATA_DIR}" AHUB_AUTH_REQUIRED="${DEV_AUTH_REQUIRED}" AHUB_AUTH_SECRET="${DEV_AUTH_SECRET}" PYTHONPATH="${PROJECT_DIR}${PYTHONPATH:+:${PYTHONPATH}}" EDEN_DEV_SERVER_URL="${VITE_URL}" npm run start
else
  AHUB_DESKTOP_DB_PATH="${DEV_DATABASE_PATH}" EDEN_USER_DATA_DIR="${DEV_USER_DATA_DIR}" AHUB_AUTH_REQUIRED="${DEV_AUTH_REQUIRED}" AHUB_AUTH_SECRET="${DEV_AUTH_SECRET}" PYTHONPATH="${PROJECT_DIR}${PYTHONPATH:+:${PYTHONPATH}}" EDEN_DEV_SERVER_URL="${VITE_URL}" npm run start
fi
