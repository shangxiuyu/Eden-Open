#!/usr/bin/env bash
#
# Fetch the standalone Node runtime that ships as Resources/bin/node.
#
# The binary is not tracked by git (~116 MB, and every clone would pay for it),
# so a release build has to produce it deliberately. Pinning the version here is
# what keeps the shipped runtime identical across build machines: ahub/pi_runtime
# and DeepSeek Harness both declare "^22.19.0 || >=24.0.0", and
# builtin_agents._has_pi_coding_runtime gates Eden's built-in agents on that same
# floor. A build machine's own Node is never a substitute — the bundled copy is
# what runs on a user's machine, where no Node may be installed at all.
#
# Use the official nodejs.org build, not a package manager's: Homebrew's binary
# links against Homebrew's OpenSSL and ICU, which do not exist on a user machine.
set -euo pipefail

NODE_VERSION="v24.21.0"

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TARGET="$REPO_ROOT/ahub-desktop/bin/node"

case "$(uname -s)-$(uname -m)" in
  Darwin-arm64)
    PLATFORM="darwin-arm64"
    SHA256="bed7eea5325e1108f32ce5228ddd6a5f0f08a499ee42aa7442aea583702f6057"
    ;;
  Darwin-x86_64)
    PLATFORM="darwin-x64"
    SHA256="1462cb3b3046b815cf8ea436d3da450ec1a9f11dac7e5a46b0ada5305d7e8097"
    ;;
  *)
    echo "No pinned Node $NODE_VERSION build for $(uname -s)-$(uname -m)." >&2
    echo "Add its platform and checksum to $0 before building here." >&2
    exit 1
    ;;
esac

ARCHIVE="node-$NODE_VERSION-$PLATFORM.tar.gz"

if [ -x "$TARGET" ] && [ "$("$TARGET" --version 2>/dev/null || true)" = "$NODE_VERSION" ]; then
  echo "Node $NODE_VERSION already in place at $TARGET"
  exit 0
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

URL="https://nodejs.org/dist/$NODE_VERSION/$ARCHIVE"
echo "Downloading $URL"
curl -fsSL -o "$WORK/$ARCHIVE" "$URL"

ACTUAL="$(shasum -a 256 "$WORK/$ARCHIVE" | awk '{print $1}')"
if [ "$ACTUAL" != "$SHA256" ]; then
  echo "Checksum mismatch for $ARCHIVE" >&2
  echo "  expected $SHA256" >&2
  echo "  actual   $ACTUAL" >&2
  exit 1
fi

tar -xzf "$WORK/$ARCHIVE" -C "$WORK"
mkdir -p "$(dirname "$TARGET")"
install -m 755 "$WORK/node-$NODE_VERSION-$PLATFORM/bin/node" "$TARGET"

echo "Installed Node $("$TARGET" --version) at $TARGET"
