#!/usr/bin/env bash
set -euo pipefail

HARNESS_ROOT="${AHUB_DEEPSEEK_HARNESS_PATH:-$HOME/.deepseek-harness}"
NODE_BIN="${AHUB_DSH_NODE_PATH:-$(which node 2>/dev/null || echo /opt/homebrew/bin/node)}"

if [[ ! -x "$NODE_BIN" ]]; then
  echo "Node runtime not found: $NODE_BIN" >&2
  echo "Set AHUB_DSH_NODE_PATH to Node 22.19+ or Node 24+." >&2
  exit 1
fi

NODE_VERSION="$("$NODE_BIN" --version | sed 's/^v//')"
NODE_MAJOR="${NODE_VERSION%%.*}"
NODE_MINOR="$(echo "$NODE_VERSION" | cut -d. -f2)"
if (( NODE_MAJOR < 22 || (NODE_MAJOR == 22 && NODE_MINOR < 19) )); then
  echo "DeepSeek Harness requires Node 22.19+ or 24+; found v$NODE_VERSION." >&2
  exit 1
fi

if [[ ! -f "$HARNESS_ROOT/packages/examples/eden-channel/src/index.ts" ]]; then
  echo "Eden Channel plugin is missing from: $HARNESS_ROOT" >&2
  exit 1
fi

cd "$HARNESS_ROOT"
export PATH="$(dirname "$NODE_BIN"):$PATH"
pnpm install

if [[ -f "native/system/scripts/build.ts" ]]; then
  (cd native/system && "$NODE_BIN" --import tsx/esm scripts/build.ts)
fi

if [[ -f "packages/examples/eden-channel/src/index.ts" ]]; then
  pnpm --filter @deepseek-ai/dsh-eden-channel run build || true
fi

echo "DeepSeek Harness is ready."
