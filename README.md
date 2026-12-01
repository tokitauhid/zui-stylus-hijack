# ZUI Stylus Hijack (Lenovo Precision Pen 3)

A systemless Magisk KeyLayout module and ZUI palm-rejection helper that frees the **Lenovo Precision Pen 3** side button from Lenovo ZUI's proprietary interception and enables reliable stylus palm rejection across **any Android note-taking, drawing, or PDF app** on **Lenovo TB138FC** (Android 14 / ZUI).

---

## Hardware / Tested On

| Component | Details |
| :--- | :--- |
| Tablet | Lenovo TB138FC (`olivine`), Android 14 / ZUI, rooted with Magisk |
| Stylus (Bluetooth HID) | Lenovo Precision Pen 3 (`vendor=0x17ef`, `product=0x612b`) |
| Digitizer (`evdev`) | `goodix_ts` / `goodix_ts,pen` (`vendor=0xbeef`, `product=0xdead`) |

---

## How It Works

```
┌──────────────────────────────────┐
│ Lenovo Precision Pen 3 (17ef:612b)│  Bluetooth HID pulses (0x0c0600, 0x0c0601)
│ goodix_ts,pen (beef:dead)         │  Digitizer buttons (331, 332)
└────────────────┬─────────────────┘
                 ▼
┌──────────────────────────────────┐
│ Magisk KeyLayout Overlay (.kl)   │  Remaps proprietary PEN_* / intercepted STYLUS_*
└────────────────┬─────────────────┘
                 ▼
┌──────────────────────────────────┐
│ Standard Android KeyEvents       │  PAGE_UP (92), PAGE_DOWN (93), BUTTON_7 (194)
└────────────────┬─────────────────┘
                 ▼
┌──────────────────────────────────┐
│ Any Stylus / Note / PDF App      │  Works natively or via Key Mapper (no ZUI lock-in)
└──────────────────────────────────┘
```

Stock ZUI maps the pen button to proprietary keycodes (`PEN_ONE_CLICK`, `PEN_TWO_CLICK`, etc.) intercepted globally by `BluetoothPenInputPolicy`, and Android 14 `PhoneWindowManager` intercepts standard `STYLUS_BUTTON_*` keys. Meanwhile, ZUI's `BigPalmInputPolicy` forces strict Goodix palm-rejection failures on any app not in its whitelist. This project fixes both.

---

## Key Mapping (`v1.2.0`)

| Gesture / Input | Raw Source | Remapped Key (`v1.2.0`) | Keycode | Notes |
| :--- | :--- | :--- | :--- | :--- |
| **Single press** | BT `0x0c0600` (`PEN_ONE_CLICK`) | `PAGE_UP` | `92` | 1 ms momentary pulse; works universally |
| **Double press** | BT `0x0c0601` (`PEN_TWO_CLICK`) | `PAGE_DOWN` | `93` | 1 ms momentary pulse; works universally |
| **Digitizer side buttons** | `331` / `332` (`STYLUS_BUTTON_*`) | `BUTTON_7` | `194` | Remapped in `Vendor_beef_Product_dead.kl` |
| **Bluetooth disconnect** | BT `0x0c0605` | `PEN_BT_DISCONNECT` | — | Preserved for ZUI battery/disconnect tracking |
| **Other BT pulses** | BT `0x0c0602`–`0x0c0604` | *(unmapped)* | — | Prevents ZUI quick-note / shortcut hijacking |

> **Hardware Note on Hold-to-Erase:** On the Precision Pen 3 + `goodix_ts` digitizer, holding the side button causes the digitizer hardware to stop reporting tip touch and hover (`ACTION_UP` / `ACTION_HOVER_EXIT` fires within 2–4 ms) until the button is released. Use single-press / double-press toggles instead of hold-while-dragging.

---

## Quick Start

1. **Build the Magisk zip:**
   ```bash
   ./scripts/build.sh
   ```

2. **Install over ADB (Magisk):**
   ```bash
   ./scripts/install.sh
   ```
   *(Pass an explicit ADB serial as `$1` if multiple devices are attached, e.g. `./scripts/install.sh <ip:port>`.)*

3. **Reboot the tablet** so Magisk mounts the keylayout overlay.

4. **Verify active keylayouts:**
   ```bash
   ./scripts/inspect-pen.sh
   ```

---

## Palm Rejection for Any Note App

By default, ZUI's `BigPalmInputPolicy` rejects third-party note apps (`mSecondaryBigpalmMode = 2`, `/sys/devices/platform/goodix_ts.0/writemode = 2`) unless they are on Lenovo's built-in whitelist or the `pen_palm_rejection_custom_packages` system setting.

### Option 1: One-Line Command (No Reboot Required)

Run once over ADB (persists across reboots; ZUI separates packages with `;`):

```bash
adb shell 'settings put system pen_palm_rejection_custom_packages "com.xnotes;com.fluidtouch.noteshelf3;com.brakefield.painter"'
```

Find any installed app's package name:

```bash
adb shell pm list packages | grep -i <appname>
```

### Option 2: Helper Script (`scripts/palm-rejection.sh`)

Adds packages safely (merges and deduplicates without overwriting existing entries):

```bash
# Add 20+ popular note, drawing, and PDF apps (xnotes, Noteshelf 3, Nebo, Flexcil, Xodo, Krita, Concepts, ibisPaint, OneNote, GoodNotes, Notewise, etc.)
./scripts/palm-rejection.sh add-common

# Add any specific app by package name
./scripts/palm-rejection.sh add com.example.notesapp

# Inspect, remove, or reset the whitelist
./scripts/palm-rejection.sh list
./scripts/palm-rejection.sh remove com.example.notesapp
./scripts/palm-rejection.sh reset
```

---

## Using the Pen Across Any Stylus App

Because `PAGE_UP` (`92`), `PAGE_DOWN` (`93`), and `BUTTON_7` (`194`) are standard Android keycodes that pass straight through ZUI and Android 14 `PhoneWindowManager`:

- **Note apps with custom pen button mapping (e.g. `xnotes`):** Open **Preferences → Stylus** and assign **Button 1** (`PAGE_UP` = single press) and **Button 2** (`PAGE_DOWN` = double press) to toggle eraser/lasso or other tools.
- **PDF readers, e-readers, and presentation apps:** Single press and double press work out of the box as page up/down or slide navigation (`Xodo`, `Moon+ Reader`, `Collabora Office`, etc.).
- **Drawing & universal per-app actions (`Infinite Painter`, `Krita`, `Concepts`, `ibisPaint`, etc.):** Use Android's **Key Mapper** app (Accessibility service) to remap `PAGE_UP` (single press) and `PAGE_DOWN` (double press) to any per-app key shortcut (e.g. `B`/`E`/`Ctrl+Z`) or touch macro.

---

## Documentation & Scripts

| File | Description |
| :--- | :--- |
| [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md) | Architecture, ROM/hardware findings, `evdev` captures, and guide for contributors |
| [scripts/build.sh](scripts/build.sh) | Packages `module/` into `dist/zui-stylus-hijack-<version>.zip` with LF validation |
| [scripts/install.sh](scripts/install.sh) | Builds and stages the Magisk module over ADB |
| [scripts/inspect-pen.sh](scripts/inspect-pen.sh) | Checks loaded `.kl` files, palm-rejection list, and live `getevent` output |
| [scripts/palm-rejection.sh](scripts/palm-rejection.sh) | Manages ZUI `pen_palm_rejection_custom_packages` for any app |
| [scripts/capture-events.py](scripts/capture-events.py) | Unbuffered raw `input_event` + filtered `logcat` diagnostic capture tool |
| [profiles/](profiles/) | Reference `.kl` keylayout profiles |

---

## Uninstallation

1. Open **Magisk Manager → Modules**, remove **ZUI Stylus Button Hijack**, and reboot.
2. Optionally clear the custom palm-rejection list:
   ```bash
   ./scripts/palm-rejection.sh reset
   ```

---

## License

This project is licensed under the [MIT License](LICENSE).
