#!/bin/bash
# Convenience wrapper to force a clean Eden/Ahub backend restart.
# This script kills all running ahub.server processes and then delegates to
# the canonical startup script, ensuring consistent environment and mode.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

echo "[restart] Forcing clean Ahub backend restart..."

# Kill all ahub.server processes regardless of port, to avoid stale backends.
pids=$(pgrep -f "ahub.server:app" 2>/dev/null || true)
if [ -n "$pids" ]; then
  echo "[restart] Stopping running ahub.server processes: ${pids}"
  echo "$pids" | xargs kill -TERM 2>/dev/null || true
  sleep 2
  echo "$pids" | xargs kill -KILL 2>/dev/null || true
fi

# Delegate to the canonical startup script, forwarding any CLI arguments.
exec ./start_ahub.sh "$@"
