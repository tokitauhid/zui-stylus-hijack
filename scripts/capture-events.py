#!/usr/bin/env python3
"""Interactive and timed unbuffered raw pen event + Android logcat capture tool."""

from __future__ import annotations

import argparse
import datetime
import os
import re
import signal
import struct
import subprocess
import sys
import threading
import time
from typing import Dict, List, Optional, Tuple

EVENT_STRUCT = struct.Struct("<QQHHi")  # arm64 struct input_event (24 bytes)

GUIDED_STEPS: List[Tuple[str, str]] = [
    ("single_click_air", "Single click the pen button in the air (away from screen)"),
    ("double_click_air", "Double click the pen button in the air"),
    ("triple_click_air", "Triple click the pen button in the air"),
    ("hold_2s_air", "Press and HOLD the pen button for ~2 seconds in the air, then release"),
    ("hold_while_hovering", "Hover pen tip over screen, press & hold button ~2 seconds, release"),
    ("hold_while_writing", "Hold pen button while touching/dragging pen on screen (e.g. inside xnotes), then release"),
]

EV_TYPES: Dict[int, str] = {
    0: "EV_SYN",
    1: "EV_KEY",
    2: "EV_REL",
    3: "EV_ABS",
    4: "EV_MSC",
}

KEY_NAMES: Dict[int, str] = {
    104: "KEY_PAGEUP",
    109: "KEY_PAGEDOWN",
    191: "KEY_F21",
    240: "KEY_UNKNOWN",
    262: "BTN_7",
    272: "BTN_LEFT",
    273: "BTN_RIGHT",
    274: "BTN_MIDDLE",
    320: "BTN_TOOL_PEN",
    321: "BTN_TOOL_RUBBER",
    329: "BTN_STYLUS3",
    330: "BTN_TOUCH",
    331: "BTN_STYLUS",
    332: "BTN_STYLUS2",
}

LOGCAT_KEEP_RE = re.compile(
    r"WindowManager.*KeyEvent|"
    r"ViewRootImpl.*(?:enqueue key|buttonState=[^0]|actionButton=[^0])|"
    r"BluetoothPen|StylusPen|InputReader|InputDispatcher|PhoneWindowManager|KeyLayoutMap|EventHub|xnotes",
    re.IGNORECASE,
)
LOGCAT_DROP_RE = re.compile(
    r"HWComposer|Scheduler|ACTION_HOVER_MOVE|TopTaskTracker|"
    r"TouchInteractionService|OrientationTouchTransformer|BigPalmInputPolicy|NoBackGesture"
)


def pick_serial(explicit: Optional[str]) -> str:
    if explicit:
        return explicit
    try:
        out = subprocess.check_output(["adb", "devices"], text=True, stderr=subprocess.DEVNULL)
        for line in out.splitlines()[1:]:
            parts = line.strip().split()
            if len(parts) >= 2 and parts[1] == "device":
                return parts[0]
    except Exception:
        pass
    print(
        "Error: No ADB device detected. Connect via USB or run 'adb connect <ip:port>', "
        "or pass --serial <serial>.",
        file=sys.stderr,
    )
    sys.exit(1)


def adb_shell(serial: str, cmd: str, timeout_s: int = 10) -> str:
    res = subprocess.run(
        ["adb", "-s", serial, "shell", cmd],
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        timeout=timeout_s,
        errors="ignore",
    )
    return res.stdout


def resolve_device_nodes(serial: str) -> Tuple[Optional[str], Optional[str], str]:
    raw = adb_shell(serial, "getevent -p", timeout_s=10)
    pen_node: Optional[str] = None
    ts_node: Optional[str] = None
    current_dev: Optional[str] = None
    for line in raw.splitlines():
        if line.startswith("add device "):
            current_dev = line.split()[-1].strip()
        elif "name:" in line and current_dev:
            if "Lenovo Precision Pen 3" in line and pen_node is None:
                pen_node = current_dev
            elif "goodix_ts,pen" in line and ts_node is None:
                ts_node = current_dev
    return pen_node, ts_node, raw


def capture_snapshot(serial: str) -> Dict[str, str]:
    kl = adb_shell(serial, "cat /system/usr/keylayout/Vendor_17ef_Product_612b.kl 2>&1").strip()
    dumpsys_pen = adb_shell(
        serial,
        "dumpsys input | grep -B3 -A20 '17ef' | head -n 45",
    ).strip()
    dumpsys_ts = adb_shell(
        serial,
        "dumpsys input | grep -B3 -A20 'goodix_ts,pen' | head -n 45",
    ).strip()
    pen_node, ts_node, _ = resolve_device_nodes(serial)

    kl_file = ""
    for line in dumpsys_pen.splitlines():
        m = re.search(r"KeyLayoutFile:\s*(\S+)", line)
        if m:
            kl_file = m.group(1)
            break

    return {
        "serial": serial,
        "keylayout": kl,
        "kl_file": kl_file,
        "dumpsys_pen": dumpsys_pen,
        "dumpsys_ts": dumpsys_ts,
        "pen_node": pen_node or "",
        "ts_node": ts_node or "",
    }


def _decode_event(tv_sec: int, tv_usec: int, ev_type: int, code: int, value: int) -> Tuple[str, str, str, float]:
    ts = tv_sec + tv_usec / 1_000_000.0
    tname = EV_TYPES.get(ev_type, f"EV_{ev_type}")
    if ev_type == 4:  # EV_MSC
        cname = "MSC_SCAN" if code == 4 else f"MSC_{code}"
        vstr = f"0x{value & 0xFFFFFFFF:08x}"
    elif ev_type == 1:  # EV_KEY
        cname = KEY_NAMES.get(code, f"KEY_{code}")
        vstr = {0: "UP", 1: "DOWN", 2: "REPEAT"}.get(value, str(value))
    elif ev_type == 0:  # EV_SYN
        cname = "SYN_REPORT" if code == 0 else f"SYN_{code}"
        vstr = str(value)
    else:
        cname = f"CODE_{code}"
        vstr = str(value)
    return tname, cname, vstr, ts


def _raw_input_reader(
    proc: subprocess.Popen[bytes],
    label: str,
    live_print: bool,
    out_events: List[Tuple[float, str, str, str, int, int]],
    err_lines: List[str],
) -> None:
    assert proc.stdout is not None
    buf = bytearray()
    t0: Optional[float] = None
    stream = proc.stdout
    while True:
        chunk = stream.read(EVENT_STRUCT.size)
        if not chunk:
            break
        buf.extend(chunk)
        while len(buf) >= EVENT_STRUCT.size:
            raw = bytes(buf[: EVENT_STRUCT.size])
            del buf[: EVENT_STRUCT.size]
            tv_sec, tv_usec, ev_type, code, value = EVENT_STRUCT.unpack(raw)
            tname, cname, vstr, ts = _decode_event(tv_sec, tv_usec, ev_type, code, value)
            if t0 is None:
                t0 = ts
            out_events.append((ts, tname, cname, vstr, code, value))
            if live_print and ev_type in (1, 4):
                print(
                    f"  [LIVE {label}] +{ts - t0:6.3f}s  {tname:<7} {cname:<16} {vstr}",
                    flush=True,
                )
    if proc.stderr is not None:
        err = proc.stderr.read().decode("utf-8", "ignore").strip()
        if err:
            err_lines.append(err)


def _text_reader(
    proc: subprocess.Popen[str],
    out_lines: List[str],
) -> None:
    assert proc.stdout is not None
    for line in proc.stdout:
        out_lines.append(line.rstrip("\r\n"))


def run_capture_window(
    serial: str,
    pen_node: Optional[str],
    ts_node: Optional[str],
    duration: int,
) -> Dict[str, object]:
    """Stream raw 24-byte input_event structs + logcat concurrently with zero stdio buffering."""
    pid_tag = f"cap_{os.getpid()}_{int(time.monotonic() * 1000)}"

    def make_raw_cmd(node: str, tag: str) -> str:
        pid_file = f"/data/local/tmp/{pid_tag}_{tag}.pid"
        if duration > 0:
            return (
                f"cat {node} & p=$!; echo $p > {pid_file}; "
                f"(sleep {duration}; kill -TERM $p 2>/dev/null; sleep 0.2; kill -KILL $p 2>/dev/null) >/dev/null 2>&1 & "
                f"k=$!; wait $p 2>/dev/null; kill $k 2>/dev/null; rm -f {pid_file}"
            )
        return f"cat {node} & p=$!; echo $p > {pid_file}; wait $p 2>/dev/null; rm -f {pid_file}"

    def make_logcat_cmd() -> str:
        pid_file = f"/data/local/tmp/{pid_tag}_log.pid"
        if duration > 0:
            return (
                f"logcat -v time -T 1 & p=$!; echo $p > {pid_file}; "
                f"(sleep {duration}; kill -TERM $p 2>/dev/null; sleep 0.2; kill -KILL $p 2>/dev/null) >/dev/null 2>&1 & "
                f"k=$!; wait $p 2>/dev/null; kill $k 2>/dev/null; rm -f {pid_file}"
            )
        return f"logcat -v time -T 1 & p=$!; echo $p > {pid_file}; wait $p 2>/dev/null; rm -f {pid_file}"

    pen_events: List[Tuple[float, str, str, str, int, int]] = []
    ts_events: List[Tuple[float, str, str, str, int, int]] = []
    logcat_lines: List[str] = []
    pen_errs: List[str] = []
    ts_errs: List[str] = []

    procs: List[subprocess.Popen] = []
    threads: List[threading.Thread] = []

    if pen_node:
        p_pen = subprocess.Popen(
            ["adb", "-s", serial, "exec-out", make_raw_cmd(pen_node, "pen")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        t_pen = threading.Thread(
            target=_raw_input_reader,
            args=(p_pen, "PEN", True, pen_events, pen_errs),
            daemon=True,
        )
        t_pen.start()
        procs.append(p_pen)
        threads.append(t_pen)

    if ts_node:
        p_ts = subprocess.Popen(
            ["adb", "-s", serial, "exec-out", make_raw_cmd(ts_node, "ts")],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            bufsize=0,
        )
        t_ts = threading.Thread(
            target=_raw_input_reader,
            args=(p_ts, "TS", False, ts_events, ts_errs),
            daemon=True,
        )
        t_ts.start()
        procs.append(p_ts)
        threads.append(t_ts)

    p_log = subprocess.Popen(
        ["adb", "-s", serial, "shell", make_logcat_cmd()],
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
        errors="ignore",
    )
    t_log = threading.Thread(target=_text_reader, args=(p_log, logcat_lines), daemon=True)
    t_log.start()
    procs.append(p_log)
    threads.append(t_log)

    interrupted = False
    try:
        if duration > 0:
            deadline = time.monotonic() + duration + 4.0
            for p in procs:
                rem = max(0.2, deadline - time.monotonic())
                try:
                    p.wait(timeout=rem)
                except subprocess.TimeoutExpired:
                    p.terminate()
        else:
            while any(p.poll() is None for p in procs):
                time.sleep(0.2)
    except KeyboardInterrupt:
        interrupted = True
    finally:
        for p in procs:
            if p.poll() is None:
                p.terminate()
        try:
            subprocess.run(
                [
                    "adb",
                    "-s",
                    serial,
                    "shell",
                    f"for f in /data/local/tmp/{pid_tag}_*.pid; do "
                    "[ -f \"$f\" ] && kill -KILL $(cat \"$f\") 2>/dev/null; "
                    "rm -f \"$f\"; done",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=5,
            )
        except Exception:
            pass
        for p in procs:
            try:
                p.wait(timeout=2)
            except Exception:
                p.kill()
        for t in threads:
            t.join(timeout=1)

    if interrupted:
        print("\n[Interrupted — remote capture processes stopped cleanly]")

    return {
        "pen": pen_events,
        "ts": ts_events,
        "logcat": logcat_lines,
        "pen_errs": pen_errs,
        "ts_errs": ts_errs,
    }


def pair_pen_timeline(
    pen_events: List[Tuple[float, str, str, str, int, int]],
) -> List[Dict[str, str]]:
    timeline: List[Dict[str, str]] = []
    t0: Optional[float] = None
    pending_scan: Optional[Tuple[float, str]] = None

    for ts, tname, cname, vstr, _, _ in pen_events:
        if t0 is None:
            t0 = ts
        rel = ts - t0
        if tname == "EV_MSC" and cname == "MSC_SCAN":
            pending_scan = (ts, vstr)
        elif tname == "EV_KEY":
            scan_hex = ""
            if pending_scan is not None and abs(ts - pending_scan[0]) < 0.05:
                scan_hex = pending_scan[1]
            pending_scan = None
            timeline.append(
                {
                    "rel": f"+{rel:.3f}s",
                    "scan": scan_hex or "-",
                    "key": cname,
                    "val": vstr,
                }
            )
        elif tname == "EV_SYN" and pending_scan is not None:
            timeline.append(
                {
                    "rel": f"+{pending_scan[0] - t0:.3f}s",
                    "scan": pending_scan[1],
                    "key": "(unmapped/no EV_KEY)",
                    "val": "-",
                }
            )
            pending_scan = None

    if pending_scan is not None and t0 is not None:
        timeline.append(
            {
                "rel": f"+{pending_scan[0] - t0:.3f}s",
                "scan": pending_scan[1],
                "key": "(unmapped/no EV_KEY)",
                "val": "-",
            }
        )
    return timeline


def filter_logcat(log_lines: List[str]) -> List[str]:
    kept: List[str] = []
    for line in log_lines:
        if LOGCAT_DROP_RE.search(line):
            continue
        if LOGCAT_KEEP_RE.search(line):
            kept.append(line)
    return kept


def format_step_summary(
    name: str,
    desc: str,
    captured: Dict[str, object],
) -> Tuple[str, Dict[str, object]]:
    pen_events: List[Tuple[float, str, str, str, int, int]] = captured["pen"]  # type: ignore[assignment]
    ts_events: List[Tuple[float, str, str, str, int, int]] = captured["ts"]  # type: ignore[assignment]
    log_lines: List[str] = captured["logcat"]  # type: ignore[assignment]
    pen_errs: List[str] = captured["pen_errs"]  # type: ignore[assignment]
    ts_errs: List[str] = captured["ts_errs"]  # type: ignore[assignment]

    timeline = pair_pen_timeline(pen_events)
    ts_keys = [(ts, tname, cname, vstr) for ts, tname, cname, vstr, _, _ in ts_events if tname in ("EV_KEY", "EV_MSC")]
    abs_count = sum(1 for _, tname, _, _, _, _ in ts_events if tname == "EV_ABS")
    logs = filter_logcat(log_lines)

    out: List[str] = [f"\n--- Step: {name} ({desc}) ---"]
    if pen_errs:
        out.append(f"[PEN STDERR]: {' | '.join(pen_errs)}")
    if ts_errs:
        out.append(f"[TS STDERR]: {' | '.join(ts_errs)}")

    out.append(f"[PEN EV_KEY/MSC_SCAN timeline: {len(timeline)} event(s), total raw structs={len(pen_events)}]")
    if timeline:
        for ev in timeline:
            out.append(f"  {ev['rel']:>9}  MSC_SCAN={ev['scan']:<12}  {ev['key']:<22} {ev['val']}")
    else:
        out.append("  (none)")

    out.append(f"[TOUCHSCREEN/PEN goodix_ts,pen: {len(ts_keys)} EV_KEY/MSC event(s), {abs_count} EV_ABS event(s)]")
    if ts_keys:
        t0_ts = ts_keys[0][0]
        for ts, tname, cname, vstr in ts_keys[:40]:
            out.append(f"  +{ts - t0_ts:6.3f}s  {tname:<7} {cname:<16} {vstr}")
        if len(ts_keys) > 40:
            out.append(f"  ... ({len(ts_keys) - 40} more EV_KEY/MSC events)")

    out.append(f"[LOGCAT filtered matches: {len(logs)} line(s)]")
    for ll in logs[:40]:
        out.append(f"  {ll}")
    if len(logs) > 40:
        out.append(f"  ... ({len(logs) - 40} more logcat lines)")

    meta = {
        "name": name,
        "pen_events": len(timeline),
        "scans": sorted({e["scan"] for e in timeline if e["scan"] != "-"}),
        "keys": sorted({f"{e['key']}:{e['val']}" for e in timeline}),
        "ts_keys": len(ts_keys),
        "ts_abs": abs_count,
        "logcat_hits": len(logs),
    }
    return "\n".join(out), meta


def build_report(
    snap: Dict[str, str],
    steps_data: List[Tuple[str, str, Dict[str, object], str, Dict[str, object]]],
) -> str:
    lines: List[str] = [
        f"Capture Timestamp: {datetime.datetime.now().isoformat(timespec='seconds')}",
        f"ADB Serial: {snap['serial']}",
        f"Active KeyLayoutFile (dumpsys): {snap['kl_file'] or '<unknown>'}",
        f"Resolved Pen Node: {snap['pen_node'] or '<not found>'}",
        f"Resolved Touch/Pen Node: {snap['ts_node'] or '<not found>'}",
        "",
        "=== Active /system/usr/keylayout/Vendor_17ef_Product_612b.kl ===",
        snap["keylayout"],
        "",
        "=== dumpsys input (17ef) ===",
        snap["dumpsys_pen"],
        "",
        "=== dumpsys input (goodix_ts,pen) ===",
        snap["dumpsys_ts"],
        "",
        "=== Combined Summary ===",
    ]
    for _, _, _, _, meta in steps_data:
        lines.append(
            f"  {meta['name']}: pen_events={meta['pen_events']} scans={meta['scans']} "
            f"keys={meta['keys']} ts_keys={meta['ts_keys']} ts_abs={meta['ts_abs']} logcat={meta['logcat_hits']}"
        )

    for name, _, captured, summary_text, _ in steps_data:
        lines.append(summary_text)
        pen_events: List[Tuple[float, str, str, str, int, int]] = captured["pen"]  # type: ignore[assignment]
        ts_events: List[Tuple[float, str, str, str, int, int]] = captured["ts"]  # type: ignore[assignment]
        log_lines: List[str] = captured["logcat"]  # type: ignore[assignment]

        lines.append(f"\n[RAW PEN structs ({len(pen_events)}) for {name}]")
        if pen_events:
            t0 = pen_events[0][0]
            for ts, tname, cname, vstr, code, val in pen_events:
                lines.append(f"  +{ts - t0:7.4f}s  {tname:<7} {cname:<16} {vstr} (code={code}, raw_val={val})")

        ts_non_abs = [(ts, tname, cname, vstr) for ts, tname, cname, vstr, _, _ in ts_events if tname != "EV_ABS"]
        lines.append(f"\n[RAW TS non-ABS events ({len(ts_non_abs)} of {len(ts_events)} total) for {name}]")
        if ts_non_abs:
            t0 = ts_non_abs[0][0]
            for ts, tname, cname, vstr in ts_non_abs:
                lines.append(f"  +{ts - t0:7.4f}s  {tname:<7} {cname:<16} {vstr}")

        lines.append(f"\n[RAW FILTERED LOGCAT for {name}]")
        lines.extend(filter_logcat(log_lines))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Unbuffered raw Lenovo Precision Pen 3 HID/input_event + Android logcat capture."
    )
    parser.add_argument("--serial", help="ADB device serial (auto-detected if omitted)")
    parser.add_argument("--duration", type=int, default=5, help="Seconds per guided/step capture (default: 5)")
    parser.add_argument(
        "--free",
        nargs="?",
        const=0,
        default=None,
        type=int,
        help="Free capture mode: optional seconds, or omit value to run until Ctrl+C",
    )
    parser.add_argument("--step", help="Run a single named capture for --duration seconds")
    parser.add_argument("--no-save", action="store_true", help="Do not save report under captures/")
    args = parser.parse_args()

    serial = pick_serial(args.serial)
    print(f"ADB target: {serial}")
    snap = capture_snapshot(serial)

    print("\n=== Active /system/usr/keylayout/Vendor_17ef_Product_612b.kl ===")
    print(snap["keylayout"] or "(empty/error)")
    if snap["kl_file"] and snap["kl_file"] != "/system/usr/keylayout/Vendor_17ef_Product_612b.kl":
        print(
            f"\nWARNING: KeyLayoutFile fell back to {snap['kl_file']} "
            "(Vendor_17ef_Product_612b.kl had a syntax/label error!)"
        )
    print(f"\nResolved Pen Node:       {snap['pen_node'] or '<not found — wake/connect pen via BT>'}")
    print(f"Resolved Touch/Pen Node: {snap['ts_node'] or '<not found>'}")

    if not snap["pen_node"] and not snap["ts_node"]:
        print("Error: No pen input nodes found.", file=sys.stderr)
        return 1

    steps_data: List[Tuple[str, str, Dict[str, object], str, Dict[str, object]]] = []

    if args.free is not None:
        dur = args.free
        desc = f"Free capture ({dur}s)" if dur > 0 else "Free capture (Ctrl+C to stop)"
        print(f"\nStarting {desc}...")
        captured = run_capture_window(serial, snap["pen_node"] or None, snap["ts_node"] or None, dur)
        summary_text, meta = format_step_summary("free_capture", desc, captured)
        print(summary_text)
        steps_data.append(("free_capture", desc, captured, summary_text, meta))
    elif args.step:
        desc = f"Single step ({args.duration}s)"
        print(f"\nStarting step '{args.step}' ({args.duration}s)...")
        captured = run_capture_window(serial, snap["pen_node"] or None, snap["ts_node"] or None, args.duration)
        summary_text, meta = format_step_summary(args.step, desc, captured)
        print(summary_text)
        steps_data.append((args.step, desc, captured, summary_text, meta))
    else:
        print(f"\nGuided capture mode ({args.duration}s per step). Open xnotes or your target app first.")
        for idx, (name, desc) in enumerate(GUIDED_STEPS, 1):
            try:
                ans = input(
                    f"\n[{idx}/{len(GUIDED_STEPS)}] {name}: {desc}\n"
                    f"  [Enter] start ({args.duration}s) | [s] skip | [q] finish > "
                ).strip().lower()
            except EOFError:
                break
            if ans == "q":
                break
            if ans == "s":
                continue
            print(f"  Capturing for {args.duration}s — perform gesture now...")
            captured = run_capture_window(serial, snap["pen_node"] or None, snap["ts_node"] or None, args.duration)
            summary_text, meta = format_step_summary(name, desc, captured)
            print(summary_text)
            steps_data.append((name, desc, captured, summary_text, meta))

    if steps_data:
        print("\n=== Combined Summary ===")
        for _, _, _, _, meta in steps_data:
            print(
                f"  {meta['name']:<22} pen_events={meta['pen_events']} scans={meta['scans']} "
                f"keys={meta['keys']} ts_keys={meta['ts_keys']} ts_abs={meta['ts_abs']} logcat={meta['logcat_hits']}"
            )
        if not args.no_save:
            root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
            cap_dir = os.path.join(root_dir, "captures")
            os.makedirs(cap_dir, exist_ok=True)
            stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
            out_path = os.path.join(cap_dir, f"capture-{stamp}.txt")
            with open(out_path, "w", encoding="utf-8") as f:
                f.write(build_report(snap, steps_data))
            print(f"\nSaved full capture report to: {out_path}")

    return 0


if __name__ == "__main__":
    signal.signal(signal.SIGINT, signal.default_int_handler)
    sys.exit(main())
