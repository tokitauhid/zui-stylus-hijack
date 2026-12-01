#!/usr/bin/env bash
set -euo pipefail

COMMON_PACKAGES=(
  com.xnotes
  com.fluidtouch.noteshelf3
  com.newskyer.draw
  com.brakefield.painter
  com.xodo.pdf.reader
  com.myscript.nebo
  com.steadfastinnovation.android.projectpapyrus
  com.flexcil.flexcilnote
  com.microsoft.office.onenote
  com.goodnotes.android.app
  com.notewise.android
  com.kilonotes.android
  com.orion.notein.global
  com.jnotes.android
  org.krita
  com.tophatch.concepts
  jp.ne.ibis.ibispaintx.app
  com.samsung.android.app.notes
  md.obsidian
  notion.id
  com.adobe.reader
)

SETTING_KEY="pen_palm_rejection_custom_packages"

usage() {
  cat << 'EOF'
Usage: palm-rejection.sh [-s <serial> | --serial <serial>] <command> [args...]

Manage ZUI's custom stylus palm-rejection whitelist (Settings.System
`pen_palm_rejection_custom_packages`) over ADB. Works immediately without a
reboot and persists across reboots (uses ZUI's native `;` delimiter).

Commands:
  list                 Show currently whitelisted packages
  add <pkg...>         Add one or more package names (deduplicated)
  add-common           Add common Android note-taking, drawing, and PDF apps
  remove <pkg>         Remove a package name from the whitelist
  reset                Clear the custom whitelist (delete the setting)
  -h, --help           Show this help message

Examples:
  ./scripts/palm-rejection.sh add-common
  ./scripts/palm-rejection.sh add com.example.notesapp
  ./scripts/palm-rejection.sh -s 192.168.1.50:5555 list
EOF
}

pick_serial() {
  local explicit="${1:-}"
  if [ -n "$explicit" ]; then
    printf '%s\n' "$explicit"
    return
  fi
  local detected
  detected="$(adb devices | awk 'NR>1 && $2=="device" {print $1; exit}')"
  if [ -n "$detected" ]; then
    printf '%s\n' "$detected"
    return
  fi
  echo "Error: No ADB device detected. Connect via USB or run 'adb connect <ip:port>', or pass -s <serial>." >&2
  exit 1
}

read_current_list() {
  local raw
  raw="$(adb -s "$SERIAL" shell settings get system "$SETTING_KEY" | tr -d '\r' | tr -d '[:space:]' | tr ',' ';')"
  if [ -z "$raw" ] || [ "$raw" = "null" ]; then
    printf '%s\n' ""
  else
    printf '%s\n' "$raw"
  fi
}

write_list() {
  local joined="$1"
  if [ -z "$joined" ]; then
    adb -s "$SERIAL" shell settings delete system "$SETTING_KEY" >/dev/null
    echo "Cleared $SETTING_KEY."
  else
    adb -s "$SERIAL" shell "settings put system $SETTING_KEY '$joined'"
    echo "Updated $SETTING_KEY:"
    printf '%s\n' "$joined" | tr ';' '\n' | sed 's/^/  - /'
  fi
}

merge_and_write() {
  local current
  current="$(read_current_list)"
  local -a merged=()
  local item existing found

  if [ -n "$current" ]; then
    IFS=';' read -r -a existing_arr <<< "$current"
    for item in "${existing_arr[@]}"; do
      [ -z "$item" ] && continue
      found=0
      for existing in "${merged[@]+"${merged[@]}"}"; do
        if [ "$existing" = "$item" ]; then
          found=1
          break
        fi
      done
      if [ "$found" -eq 0 ]; then
        merged+=("$item")
      fi
    done
  fi

  for item in "$@"; do
    [ -z "$item" ] && continue
    found=0
    for existing in "${merged[@]+"${merged[@]}"}"; do
      if [ "$existing" = "$item" ]; then
        found=1
        break
      fi
    done
    if [ "$found" -eq 0 ]; then
      merged+=("$item")
    fi
  done

  local joined=""
  if [ "${#merged[@]}" -gt 0 ]; then
    local IFS=';'
    joined="${merged[*]}"
  fi
  write_list "$joined"
}

remove_and_write() {
  local target="$1"
  local current
  current="$(read_current_list)"
  if [ -z "$current" ]; then
    echo "$SETTING_KEY is already empty."
    return
  fi

  local -a kept=()
  local item
  IFS=';' read -r -a existing_arr <<< "$current"
  for item in "${existing_arr[@]}"; do
    [ -z "$item" ] && continue
    if [ "$item" != "$target" ]; then
      kept+=("$item")
    fi
  done

  local joined=""
  if [ "${#kept[@]}" -gt 0 ]; then
    local IFS=';'
    joined="${kept[*]}"
  fi
  write_list "$joined"
}

EXPLICIT_SERIAL=""
while [ "$#" -gt 0 ]; do
  case "$1" in
    -s|--serial)
      if [ "$#" -lt 2 ]; then
        echo "Error: $1 requires a device serial argument." >&2
        exit 1
      fi
      EXPLICIT_SERIAL="$2"
      shift 2
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    -*)
      echo "Error: Unknown option '$1'." >&2
      usage >&2
      exit 1
      ;;
    *)
      break
      ;;
  esac
done

if [ "$#" -lt 1 ]; then
  usage >&2
  exit 1
fi

CMD="$1"
shift

SERIAL="$(pick_serial "$EXPLICIT_SERIAL")"
echo "Target ADB device: $SERIAL"

case "$CMD" in
  list)
    if [ "$#" -ne 0 ]; then
      echo "Error: 'list' does not take extra arguments." >&2
      exit 1
    fi
    cur="$(read_current_list)"
    if [ -z "$cur" ]; then
      echo "$SETTING_KEY: (not set)"
    else
      echo "$SETTING_KEY:"
      printf '%s\n' "$cur" | tr ';' '\n' | sed '/^$/d; s/^/  - /'
    fi
    ;;
  add)
    if [ "$#" -lt 1 ]; then
      echo "Error: 'add' requires at least one package name." >&2
      exit 1
    fi
    # Support passing semicolon/comma-separated or space-separated package names
    expanded=()
    for arg in "$@"; do
      normalized="${arg//,/;}"
      IFS=';' read -r -a parts <<< "$normalized"
      for p in "${parts[@]}"; do
        [ -n "$p" ] && expanded+=("$p")
      done
    done
    if [ "${#expanded[@]}" -eq 0 ]; then
      echo "Error: No valid package names provided." >&2
      exit 1
    fi
    merge_and_write "${expanded[@]}"
    ;;
  add-common)
    if [ "$#" -ne 0 ]; then
      echo "Error: 'add-common' does not take extra arguments." >&2
      exit 1
    fi
    merge_and_write "${COMMON_PACKAGES[@]}"
    ;;
  remove)
    if [ "$#" -ne 1 ]; then
      echo "Error: 'remove' requires exactly one package name." >&2
      exit 1
    fi
    remove_and_write "$1"
    ;;
  reset)
    if [ "$#" -ne 0 ]; then
      echo "Error: 'reset' does not take extra arguments." >&2
      exit 1
    fi
    write_list ""
    ;;
  *)
    echo "Error: Unknown command '$CMD'." >&2
    usage >&2
    exit 1
    ;;
esac
