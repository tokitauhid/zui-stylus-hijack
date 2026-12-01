#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
ROOT_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
MODULE_DIR="$ROOT_DIR/module"
DIST_DIR="$ROOT_DIR/dist"
VERSION="$(grep '^version=' "$MODULE_DIR/module.prop" | cut -d= -f2)"
OUT_ZIP="$DIST_DIR/zui-stylus-hijack-${VERSION}.zip"

mkdir -p "$DIST_DIR"

python3 - "$MODULE_DIR" "$OUT_ZIP" << 'PY'
import os
import sys
import zipfile

module_dir, out_zip = sys.argv[1], sys.argv[2]

with zipfile.ZipFile(out_zip, "w", compression=zipfile.ZIP_DEFLATED) as zf:
    for root, _, files in os.walk(module_dir):
        for fname in sorted(files):
            full_path = os.path.join(root, fname)
            rel_path = os.path.relpath(full_path, module_dir).replace(os.sep, "/")
            with open(full_path, "rb") as f:
                data = f.read()
            if b"\r" in data and rel_path.endswith((".kl", ".sh", ".prop", "update-binary", "updater-script")):
                raise SystemExit(f"CRLF detected in {rel_path}; expected Unix LF")
            zi = zipfile.ZipInfo(rel_path)
            zi.compress_type = zipfile.ZIP_DEFLATED
            mode = 0o755 if (rel_path.endswith(("update-binary", ".sh"))) else 0o644
            zi.external_attr = ((0o100000 | mode) << 16)
            zf.writestr(zi, data)

print(f"Built {out_zip} ({os.path.getsize(out_zip)} bytes)")
PY

python3 -m zipfile -l "$OUT_ZIP"
