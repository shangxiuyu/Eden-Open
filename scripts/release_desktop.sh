#!/usr/bin/env bash
# ==============================================================================
# Eden Desktop Application Packaging & Release Script
# Builds Frontend, Prepares Backend Runtime, and Packages macOS DMG / Windows EXE
# Usage: bash scripts/release_desktop.sh [--mac | --win | --all]
# ==============================================================================
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$PROJECT_ROOT"

TARGET="${1:---mac}"

echo "=========================================================="
echo "🚀 Eden Desktop Release Packaging Workflow"
echo "Target Platform: $TARGET"
echo "=========================================================="

echo "==> [1/4] Building Frontend assets..."
cd "$PROJECT_ROOT/ahub/frontend"
npm install --silent
npm run build
BUILD_TIME=$(date -u +"%Y-%m-%dT%H:%M:%SZ")
VERSION_TAG=$(date +"%Y.%m.%d.%H%M")
cat <<EOF > "$PROJECT_ROOT/ahub/frontend/dist/version.json"
{
  "version": "$VERSION_TAG",
  "build_time": "$BUILD_TIME",
  "bundle_hash": "desktop-release-build",
  "changelog": "桌面端随包内置前端 ($VERSION_TAG)"
}
EOF
echo "✓ Frontend build complete: ahub/frontend/dist (version: $VERSION_TAG)"

echo "==> [2/4] Preparing Desktop Runtimes..."
cd "$PROJECT_ROOT/ahub-desktop"
npm install --silent
if [ "${EDEN_BUNDLE_PI_NODE_MODULES:-0}" = "1" ]; then
    npm run prepare:pi-runtime
fi
if [ "${EDEN_BUNDLE_NODE:-0}" = "1" ]; then
    bash "$PROJECT_ROOT/scripts/fetch_node_runtime.sh"
fi

echo "==> [3/4] Building and verifying embedded Python Backend Runtime..."
PYTHON_BIN="${PYTHON_BIN:-}"
if [ -z "$PYTHON_BIN" ]; then
    for candidate in "$PROJECT_ROOT/.venv-build/bin/python" python3 /usr/local/bin/python3.13 python3.13 python3.12 python3.11; do
        if [ -x "$candidate" ] && "$candidate" -m PyInstaller --version >/dev/null 2>&1; then
            PYTHON_BIN="$candidate"
            break
        elif command -v "$candidate" >/dev/null 2>&1 && "$candidate" -m PyInstaller --version >/dev/null 2>&1; then
            PYTHON_BIN="$candidate"
            break
        fi
    done
fi
if [ -z "$PYTHON_BIN" ]; then
    echo "Error: No Python interpreter with PyInstaller found." >&2
    exit 1
fi
echo "Using Python for backend build: $PYTHON_BIN"
"$PYTHON_BIN" scripts/build_backend_runtime.py
node scripts/verify_backend_runtime.js

echo "==> [4/4] Executing Electron Builder for $TARGET..."
if [ "$TARGET" = "--mac" ] || [ "$TARGET" = "--all" ]; then
    npm run build:selection-helper || true
    npm run build:mac
    echo "✓ macOS DMG package generated in ahub-desktop/dist/"
fi

if [ "$TARGET" = "--win" ] || [ "$TARGET" = "--all" ]; then
    npm run build:win
    echo "✓ Windows installer generated in ahub-desktop/dist/"
fi

echo "=========================================================="
echo "🎉 Packaging Finished Successfully!"
echo "Outputs:"
ls -lh "$PROJECT_ROOT/ahub-desktop/dist"/*.dmg "$PROJECT_ROOT/ahub-desktop/dist"/*.exe "$PROJECT_ROOT/ahub-desktop/dist"/*.yml 2>/dev/null || true
echo "=========================================================="
