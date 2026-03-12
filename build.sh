#!/usr/bin/env bash
# Build a standalone sysex_bridge executable using PyInstaller.
# Output: dist/sysex_bridge  (single file, no Python install required)
#
# Usage:
#   ./build.sh
#
# Distribute by sharing:
#   dist/sysex_bridge          ← the executable
#   configs/tr-editor.yaml     ← (or any custom config)
#
# Run on the target machine:
#   ./sysex_bridge configs/tr-editor.yaml
#   ./sysex_bridge --list-ports
#
# Note: the binary is platform-specific. Build on macOS to target macOS,
# build on Windows to target Windows, etc.
#
# macOS Gatekeeper: if users downloaded the binary from the internet,
# macOS may block it. They can unblock with:
#   xattr -d com.apple.quarantine sysex_bridge

set -e

SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$SCRIPT_DIR"

# Create/use a local venv for the build toolchain
if [ ! -d ".venv" ]; then
    echo "Creating virtual environment..."
    python3 -m venv .venv
fi

source .venv/bin/activate

echo "Installing dependencies..."
python3 -m pip install --quiet -r requirements.txt
python3 -m pip install --quiet pyinstaller

echo "Building executable..."
pyinstaller \
    --onefile \
    --name sysex_bridge \
    --distpath dist \
    --workpath build \
    --specpath build \
    --clean \
    sysex_bridge.py

echo ""
echo "Done. Executable: dist/sysex_bridge"
echo "Share dist/sysex_bridge alongside your configs/ folder."
