#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
VERSION="$(grep '^version=' "$ROOT_DIR/module/module.prop" | cut -d= -f2)"
OUT_ZIP="$ROOT_DIR/dist/zui-stylus-hijack-${VERSION}.zip"
REMOTE_ZIP="/data/local/tmp/zui-stylus-hijack.zip"

pick_serial() {
  if [ -n "${1:-}" ]; then
    printf '%s\n' "$1"
    return
  fi
  local detected
  detected="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
  if [ -n "$detected" ]; then
    printf '%s\n' "$detected"
  else
    echo "Error: No ADB device detected. Connect via USB or run 'adb connect <ip:port>', or pass serial as \$1." >&2
    exit 1
  fi
}

SERIAL="$(pick_serial "${1:-}")"
echo "Target ADB device: $SERIAL"

"$SCRIPT_DIR/build.sh"

adb -s "$SERIAL" push "$OUT_ZIP" "$REMOTE_ZIP"
adb -s "$SERIAL" shell "su -c 'magisk --install-module $REMOTE_ZIP'"
adb -s "$SERIAL" shell "rm -f $REMOTE_ZIP"

echo ""
echo "Module ${VERSION} staged in /data/adb/modules_update/zui_stylus_hijack."
echo "Reboot your tablet to activate the keylayout overlay, then run:"
echo "  $SCRIPT_DIR/inspect-pen.sh $SERIAL"
