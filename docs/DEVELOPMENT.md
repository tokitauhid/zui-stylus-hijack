# Development & Internals Guide

Technical reference for anyone extending, debugging, or porting **zui-stylus-hijack** to other key mappings, note apps, or Lenovo ZUI devices.

---

## 1. Input Devices & KeyLayout Architecture

On the Lenovo TB138FC (`olivine`, Android 14 / ZUI), stylus input is split across two completely separate kernel input devices:

| Kernel Device | Name | Bus / VID / PID | Active KeyLayout | Role |
| :--- | :--- | :--- | :--- | :--- |
| `/dev/input/event11` (varies) | `Lenovo Precision Pen 3` | BT (`0x0005`), `17ef:612b` | `Vendor_17ef_Product_612b.kl` | Side-button HID gesture pulses (`0x0c0600`–`0x0c0605`) |
| `/dev/input/event7` | `goodix_ts,pen` | Virtual (`0x0000`), `beef:dead` | `Vendor_beef_Product_dead.kl` | Active stylus tip coordinates, tilt, pressure, `BTN_STYLUS`/`BTN_STYLUS2` |
| `/dev/input/event6` | `goodix_ts` | Virtual (`0x0000`), `beef:dead` | `Vendor_beef_Product_dead.kl` | Finger multi-touch |

### Critical Rule for `Vendor_beef_Product_dead.kl`

Both **`goodix_ts`** (finger touchscreen) and **`goodix_ts,pen`** (stylus digitizer) share the exact same `vendor=0xbeef, product=0xdead`.

Because of this, `module/system/usr/keylayout/Vendor_beef_Product_dead.kl` **must be cloned from the full stock `/system/usr/keylayout/Generic.kl`**, modifying only scan codes `331` and `332`:

```kl
key 331   BUTTON_7
key 332   BUTTON_7
```

A minimal `.kl` with only keys `331`/`332` would drop standard touch/button definitions (`BTN_TOUCH`, power/volume/navigation keys) if bound to `goodix_ts`.

---

## 2. Observed HID Usages & `evdev` Behavior

Captured directly with [`scripts/capture-events.py`](../scripts/capture-events.py) reading raw 24-byte arm64 `struct input_event` records:

| BT HID Usage (`MSC_SCAN`) | Stock ZUI Label | Emitted Behavior on Precision Pen 3 | Mapped in `v1.2.0` |
| :--- | :--- | :--- | :--- |
| `0x0c0600` | `PEN_ONE_CLICK` | 1 ms momentary DOWN/UP pulse on single click | `PAGE_UP` (`92`) |
| `0x0c0601` | `PEN_TWO_CLICK` | 1 ms momentary DOWN/UP pulse on double click | `PAGE_DOWN` (`93`) |
| `0x0c0602` | `PEN_THREE_CLICK` | Momentary pulse on triple click | *(unmapped)* |
| `0x0c0603` | `PEN_LONG_CLICK` | Momentary pulse ~300–900 ms into a hold | *(unmapped)* |
| `0x0c0604` | `PEN_PRESS_CLICK` | Momentary press/gesture pulse | *(unmapped)* |
| `0x0c0605` | `PEN_BT_DISCONNECT` | Emitted on Bluetooth disconnect | `PEN_BT_DISCONNECT` |

On `goodix_ts,pen` (`/dev/input/event7`):
- Holding the side button while the pen tip is hovering/touching the screen emits a real hold state (`EV_KEY` `BTN_STYLUS2` `332` DOWN on press, UP on release).

---

## 3. Verified ROM & Hardware Pitfalls

These behaviors were verified against live captures, `dumpsys input`, `/system/lib64/libinput.so`, `/system/lib64/libinputflinger.so`, and `/system/framework/services.jar`:

### A. Android 14 `PhoneWindowManager` Swallows `STYLUS_BUTTON_*`
In `services.jar` (`classes2.dex`), `PhoneWindowManager.interceptKeyBeforeDispatching` / `interceptKeyBeforeQueueing` explicitly handles `KEYCODE_STYLUS_BUTTON_PRIMARY/SECONDARY/TERTIARY/TAIL` (`308`–`311`). In addition, AOSP `InputReader` on this ROM reports `ExternalStylusConnected: false` and does not fuse Bluetooth `Lenovo Precision Pen 3` buttons into `goodix_ts,pen`'s `MotionEvent.buttonState`.

### B. `KeyLayoutMap` Rejects `F21` (Silent Fallback to `Generic.kl`)
Attempting to map `F21` in a `.kl` file on this ROM causes Android's native `KeyLayoutMap` parser to fail and **silently fall back to `/system/usr/keylayout/Generic.kl`**, resulting in `KeyEvent:0` (`KEYCODE_UNKNOWN`). Always verify with `dumpsys input` after reboot that `KeyLayoutFile:` points to your overlay `.kl`, not `Generic.kl`.

Verified key labels present in `/system/lib64/libinput.so` on this ROM include:
- `PAGE_UP` (`92`), `PAGE_DOWN` (`93`)
- `BUTTON_1` .. `BUTTON_16` (including `BUTTON_7` = `194`)
- `BUTTON_A`, `BUTTON_B`, `BUTTON_C`, `BUTTON_X`, `BUTTON_Y`, `BUTTON_Z`, `BUTTON_L1`, `BUTTON_L2`, `BUTTON_R1`, `BUTTON_R2`, `BUTTON_THUMBL`, `BUTTON_THUMBR`, `BUTTON_START`, `BUTTON_SELECT`, `BUTTON_MODE`
- `PEN_ONE_CLICK`, `PEN_TWO_CLICK`, `PEN_THREE_CLICK`, `PEN_LONG_CLICK`, `PEN_PRESS_CLICK`, `PEN_BT_DISCONNECT`

### C. Digitizer Drops Tip Coordinates When Button Is Held (Hardware Limitation)
Checking `/system/lib64/libinputflinger.so` showed stock AOSP inputflinger with no ZUI touch-blocking patch for `BTN_STYLUS2`. However, live logs proved that when the pen side button is pressed mid-stroke:
1. `goodix_ts,pen` fires `ACTION_UP` (with no `ACTION_HOVER_ENTER`) within ~2–4 ms of the button press.
2. Zero `MotionEvent` touch/hover events arrive from the digitizer while the button remains held.
3. Only after releasing the button does the digitizer resume reporting `ACTION_DOWN` / `ACTION_HOVER_ENTER`.

Consequently, **true hold-while-dragging erase is prevented by the pen/digitizer firmware**, whereas **single-press / double-press toggles** work reliably.

### D. Line Endings
`.kl`, `.sh`, `.prop`, `update-binary`, and `updater-script` must use Unix LF (`\n`). [`scripts/build.sh`](../scripts/build.sh) fails the build if any `\r` byte is found.

---

## 4. ZUI `services.jar` Internals

### ZUI Stylus Key Interception (`classes3.dex`)
`PhoneWindowManagerDelegate` calls `ZuiPhoneWindowManager` → `ZuiInputManager` → `StylusPenInputManager` → `BluetoothPenInputPolicy.processKeyEventKeyBeforeQueueing`:
- Looks up ZUI keycodes by string (`KEYCODE_PEN_ONE_CLICK`, `KEYCODE_PEN_TWO_CLICK`, `KEYCODE_PEN_THREE_CLICK`, `KEYCODE_PEN_LONG_CLICK`, `KEYCODE_PEN_PRESS_CLICK`, `KEYCODE_PEN_BT_DISCONNECT`).
- Remapping `0x0c0600` / `0x0c0601` away from `PEN_*` labels prevents ZUI from intercepting them, while leaving `0x0c0605` as `PEN_BT_DISCONNECT` preserves ZUI's connection/lost-pen tracking.

### ZUI Dynamic Palm Rejection (`BigPalmInputPolicy`, `classes3.dex`)
When the foreground app changes, `BigPalmInputPolicy.updateBigPalmInfoStatus()` calls `isPenWhiteApp(topPackageName)`:
1. Checks `WhiteListManager.isBigpalmWhitePackage(pkg)`.
2. Checks `mPalmRejectionCustomPackages.contains(pkg)` (populated from `Settings.System` key `pen_palm_rejection_custom_packages` and live-updated via `BigPalmContentObserver`). Note that Lenovo's `PenService.apk` (`SystemSettings.getPenPalmRejectionCustomPackages` / `PalmRejectionAppsActivity`) splits and joins this setting with semicolons (`;`).

If `isPenWhiteApp()` returns `false`, ZUI sets `mSecondaryBigpalmMode = 2` (`notifyCurrentTopWhiteApp: reject : 0`) if `isGameAppPackage(pkg)` is `true` (e.g., if the app was added to ZUI Game Mode), or `0` otherwise, and writes that value to `/sys/devices/platform/goodix_ts.0/writemode` via HIDL `vendor.lenovo.hardware.touchscreen@1.0-service`. Whitelisted packages receive `mode = 1` (`writemode = 1`).

---

## 5. Developer Tooling

- **Capture raw `evdev` structs + filtered `logcat`:**
  ```bash
  ./scripts/capture-events.py --free 15
  ```
  Writes full reports to `captures/` (gitignored).
- **Inspect active keylayouts, palm-rejection list, and live nodes:**
  ```bash
  ./scripts/inspect-pen.sh
  ```
- **Build & verify module zip without pushing:**
  ```bash
  ./scripts/build.sh
  ```

---

## 6. Ideas for Further Development

- **3rd Action on Long Press:** `0x0c0603` / `0x0c0604` fires a momentary pulse ~300–900 ms into a hold. Mapping one of them to e.g. `BUTTON_7` or `BUTTON_8` gives a 3-way binding (single press, double press, long press) without needing ZUI.
- **Persistent Auto-Whitelist Service Script:** Add a `service.sh` inside the Magisk module to merge common note apps or watch installed packages on boot into `pen_palm_rejection_custom_packages`.
- **Additional ZUI Stylus Models:** Support other devices listed in `/system/etc/pen/pen_config.xml` (`Lenovo Tab Pen Plus`, `Lenovo Tab Pen`) by capturing their `vendor`/`product` IDs and HID usages with `scripts/capture-events.py`.
