#!/usr/bin/env bash
set -euo pipefail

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

echo ""
echo "=== Active Vendor_17ef_Product_612b.kl ==="
adb -s "$SERIAL" shell "cat /system/usr/keylayout/Vendor_17ef_Product_612b.kl"

echo ""
echo "=== Active Vendor_beef_Product_dead.kl (keys 331/332) ==="
adb -s "$SERIAL" shell "grep -E '^key (331|332)\\b' /system/usr/keylayout/Vendor_beef_Product_dead.kl 2>&1 || true"

echo ""
echo "=== ZUI Custom Palm Rejection Whitelist ==="
adb -s "$SERIAL" shell "settings get system pen_palm_rejection_custom_packages"

echo ""
echo "=== dumpsys input (17ef:612b & goodix_ts,pen) ==="
adb -s "$SERIAL" shell "dumpsys input | grep -B3 -A12 -E '17ef|goodix_ts,pen'" || true

echo ""
echo "=== Resolving event nodes ==="
PEN_EV="$(adb -s "$SERIAL" shell "getevent -p" | awk '
  /^add device/ { dev=$NF }
  /Lenovo Precision Pen 3/ { print dev; exit }
' | tr -d '\r')"
TS_EV="$(adb -s "$SERIAL" shell "getevent -p" | awk '
  /^add device/ { dev=$NF }
  /goodix_ts,pen/ { print dev; exit }
' | tr -d '\r')"

echo "Lenovo Precision Pen 3 node: ${PEN_EV:-<not connected>}"
echo "goodix_ts,pen node:          ${TS_EV:-<not found>}"

if [ -z "$PEN_EV" ] && [ -z "$TS_EV" ]; then
  echo "No pen input devices found. Wake the pen and re-run."
  exit 1
fi

echo ""
echo "Press, hold, and double-click the pen button (and touch the screen) now."
echo "Press Ctrl+C to stop."
if [ -n "$PEN_EV" ] && [ -n "$TS_EV" ]; then
  adb -s "$SERIAL" shell "getevent -lt $PEN_EV & getevent -lt $TS_EV & wait"
elif [ -n "$PEN_EV" ]; then
  adb -s "$SERIAL" shell "getevent -lt $PEN_EV"
else
  adb -s "$SERIAL" shell "getevent -lt $TS_EV"
fi
