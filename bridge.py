#!/usr/bin/env python3
"""
bridge.py - MIDI CC → scroll event bridge.

Reads a YAML config, listens for relative CC messages from a MIDI device,
and translates them into scroll events on the target app's knobs.

Usage:
    python bridge.py configs/tr-editor.yaml
    python bridge.py configs/tr-editor.yaml --port 2     # force MIDI port index
    python bridge.py configs/tr-editor.yaml --list-ports # print available ports
"""

import sys
import time
import argparse
import yaml
import rtmidi
import Quartz


# ── Window helpers ────────────────────────────────────────────────────────────

def get_window_origin(title):
    """Return (x, y) of the first on-screen window whose kCGWindowName or
    kCGWindowOwnerName contains *title*."""
    window_list = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    )
    for w in window_list:
        name  = w.get("kCGWindowName")      or ""
        owner = w.get("kCGWindowOwnerName") or ""
        if title in name or title in owner:
            b = w["kCGWindowBounds"]
            if b["Width"] > 0 and b["Height"] > 0:
                return int(b["X"]), int(b["Y"])
    return None


# ── Event helpers ─────────────────────────────────────────────────────────────

def scroll_at(x, y, delta):
    event = Quartz.CGEventCreateScrollWheelEvent(
        None, Quartz.kCGScrollEventUnitLine, 1, delta
    )
    Quartz.CGEventSetLocation(event, Quartz.CGPoint(x, y))
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def click_at(x, y):
    pt = Quartz.CGPoint(x, y)
    for kind in (Quartz.kCGEventLeftMouseDown, Quartz.kCGEventLeftMouseUp):
        event = Quartz.CGEventCreateMouseEvent(None, kind, pt, Quartz.kCGMouseButtonLeft)
        Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


# ── MIDI helpers ──────────────────────────────────────────────────────────────

def decode_relative(value):
    """2's-complement relative encoding: 65–127 → positive, 1–63 → negative."""
    return value - 128 if value > 64 else value


def find_port(midi_in, keyword="BCR"):
    """Return the index of the first port whose name contains *keyword*."""
    for i, name in enumerate(midi_in.get_ports()):
        if keyword.upper() in name.upper():
            return i
    return None


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="MIDI CC → scroll bridge")
    parser.add_argument("config", help="Path to a YAML config file")
    parser.add_argument("--port",       type=int, default=None, help="Force MIDI port index")
    parser.add_argument("--list-ports", action="store_true",    help="List MIDI ports and exit")
    args = parser.parse_args()

    # ── List ports mode ────────────────────────────────────────────────────────
    midi_in = rtmidi.MidiIn()
    ports   = midi_in.get_ports()

    if args.list_ports:
        if not ports:
            print("No MIDI input ports found.")
        else:
            print("Available MIDI input ports:")
            for i, name in enumerate(ports):
                print(f"  {i}: {name}")
        sys.exit(0)

    # ── Load config ────────────────────────────────────────────────────────────
    with open(args.config) as f:
        config = yaml.safe_load(f)

    window_title = config["window_title"]
    sensitivity  = config.get("scroll_sensitivity", 1)

    cc_map = {ctrl["cc"]: ctrl for ctrl in config["controls"]}

    # ── Open MIDI port ─────────────────────────────────────────────────────────
    if not ports:
        print("No MIDI input ports found.")
        sys.exit(1)

    if args.port is not None:
        port_index = args.port
    else:
        port_index = find_port(midi_in)
        if port_index is None:
            print("BCR2000 not found. Available ports:")
            for i, name in enumerate(ports):
                print(f"  {i}: {name}")
            print("\nRe-run with --port <index> to choose manually.")
            sys.exit(1)

    midi_in.open_port(port_index)
    print(f"MIDI port : {ports[port_index]}")
    print(f"Target    : {window_title}")
    print(f"Controls  : {len(cc_map)}")
    print("Press Ctrl+C to stop.\n")

    # ── Window position cache (polled every 2 s) ───────────────────────────────
    POLL_INTERVAL = 2.0
    cached_origin = [None]
    last_poll     = [0.0]

    def get_origin():
        now = time.monotonic()
        if now - last_poll[0] > POLL_INTERVAL or cached_origin[0] is None:
            cached_origin[0] = get_window_origin(window_title)
            last_poll[0]     = now
        return cached_origin[0]

    # ── MIDI callback ──────────────────────────────────────────────────────────
    def on_message(message, _):
        msg = message[0]
        if len(msg) < 3:
            return
        status, cc, value = msg[0], msg[1], msg[2]

        if (status & 0xF0) != 0xB0:   # only CC messages
            return
        if cc not in cc_map:
            return

        origin = get_origin()
        if not origin:
            print(f"Warning: '{window_title}' not found on screen", flush=True)
            return

        ctrl = cc_map[cc]
        x = origin[0] + ctrl["offset_x"]
        y = origin[1] + ctrl["offset_y"]

        if ctrl.get("type", "scroll") == "click":
            click_at(x, y)
        else:
            delta = decode_relative(value) * sensitivity
            if delta != 0:
                scroll_at(x, y, delta)

    midi_in.set_callback(on_message)

    # ── Run until interrupted ──────────────────────────────────────────────────
    try:
        while True:
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        midi_in.close_port()


if __name__ == "__main__":
    main()
