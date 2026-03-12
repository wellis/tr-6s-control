#!/usr/bin/env python3
"""
capture.py - Record knob/button coordinates relative to an app window.

Hover over each control — position is recorded automatically after 3 seconds.
Writes a ready-to-use config file to configs/<slug>.yaml.

Usage:
    python capture.py                          # full capture, TR Editor
    python capture.py "Window Title"           # full capture, custom app
    python capture.py --partial configs/x.yaml # only capture controls with offset 0,0
"""

import sys
import os
import re
import time
import argparse
import yaml
import Quartz

# ── Control definitions ───────────────────────────────────────────────────────
# (name, CC, type) in capture order: row by row, left to right.
# type "scroll" → encoder knob   type "click" → toggle button

CONTROLS = [
    # GROUP 1 — top encoders (CC 1–6): INST FX
    ("BD INST FX",          1,  "scroll"),
    ("SD INST FX",          2,  "scroll"),
    ("LT INST FX",          3,  "scroll"),
    ("HC INST FX",          4,  "scroll"),
    ("CH INST FX",          5,  "scroll"),
    ("OH INST FX",          6,  "scroll"),

    # GROUP 2 — encoders (CC 9–16): global controls
    ("ACCENT",              9,  "scroll"),
    ("REVERB LEVEL",       10,  "scroll"),
    ("REVERB TIME",        11,  "scroll"),
    ("DELAY LEVEL",        12,  "scroll"),
    ("DELAY TIME",         13,  "scroll"),
    ("DELAY FEEDBACK",     14,  "scroll"),
    ("MASTER FX CTRL",     15,  "scroll"),
    ("AUTO FILL CYCLE",    16,  "scroll"),

    # BUTTONS (CC 71–72): on/off toggles
    ("MASTER FX ON/OFF",   71,  "click"),
    ("AUTO FILL ON/OFF",   72,  "click"),

    # ENCODERS row 1 (CC 81–86): TUNE
    ("BD TUNE",            81,  "scroll"),
    ("SD TUNE",            82,  "scroll"),
    ("LT TUNE",            83,  "scroll"),
    ("HC TUNE",            84,  "scroll"),
    ("CH TUNE",            85,  "scroll"),
    ("OH TUNE",            86,  "scroll"),

    # ENCODERS row 2 (CC 89–94): DECAY
    ("BD DECAY",           89,  "scroll"),
    ("SD DECAY",           90,  "scroll"),
    ("LT DECAY",           91,  "scroll"),
    ("HC DECAY",           92,  "scroll"),
    ("CH DECAY",           93,  "scroll"),
    ("OH DECAY",           94,  "scroll"),

    # ENCODERS row 3 (CC 97–102): CTRL
    ("BD CTRL",            97,  "scroll"),
    ("SD CTRL",            98,  "scroll"),
    ("LT CTRL",            99,  "scroll"),
    ("HC CTRL",           100,  "scroll"),
    ("CH CTRL",           101,  "scroll"),
    ("OH CTRL",           102,  "scroll"),
]

DEFAULT_WINDOW_TITLE = "TR Editor"
SCROLL_SENSITIVITY   = 1


# ── Helpers ───────────────────────────────────────────────────────────────────

def get_mouse_pos():
    event = Quartz.CGEventCreate(None)
    pos   = Quartz.CGEventGetLocation(event)
    return int(pos.x), int(pos.y)


def get_window_origin(title):
    """Return (x, y) of the top-left corner of the first on-screen window
    whose kCGWindowName or kCGWindowOwnerName contains *title*."""
    window_list = Quartz.CGWindowListCopyWindowInfo(
        Quartz.kCGWindowListOptionOnScreenOnly
        | Quartz.kCGWindowListExcludeDesktopElements,
        Quartz.kCGNullWindowID,
    )
    for w in window_list:
        name  = w.get("kCGWindowName")  or ""
        owner = w.get("kCGWindowOwnerName") or ""
        if title in name or title in owner:
            b = w["kCGWindowBounds"]
            if b["Width"] > 0 and b["Height"] > 0:
                return int(b["X"]), int(b["Y"])
    return None


def title_to_slug(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-")


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="Record control coordinates for a bridge config")
    parser.add_argument("window_title", nargs="?", default=None,
                        help="Window title to target (default: TR Editor)")
    parser.add_argument("--partial", metavar="CONFIG",
                        help="Load an existing config and only capture controls with offset 0,0")
    args = parser.parse_args()

    # ── Partial mode: load existing config, skip already-captured controls ─────
    existing_by_cc = {}
    output_path    = None

    if args.partial:
        with open(args.partial) as f:
            existing = yaml.safe_load(f)
        window_title = existing["window_title"]
        output_path  = args.partial
        for ctrl in existing["controls"]:
            existing_by_cc[ctrl["cc"]] = ctrl
        print(f"Partial mode — loaded {len(existing_by_cc)} controls from {args.partial}")
        pending = [(n, cc, t) for n, cc, t in CONTROLS
                   if existing_by_cc.get(cc, {}).get("offset_x", 0) == 0
                   and existing_by_cc.get(cc, {}).get("offset_y", 0) == 0]
        print(f"Controls needing capture: {len(pending)}\n")
    else:
        window_title = args.window_title or DEFAULT_WINDOW_TITLE
        pending      = CONTROLS

    # ── Find window ────────────────────────────────────────────────────────────
    origin = get_window_origin(window_title)
    if not origin:
        print(f"Error: window '{window_title}' not found. Is the app open?")
        sys.exit(1)

    win_x, win_y = origin
    print(f"Found '{window_title}' at ({win_x}, {win_y})")
    print("Hover over each control — position is captured automatically after 3 seconds.")
    print("Press Ctrl+C to abort.\n")

    # ── Capture loop ───────────────────────────────────────────────────────────
    for name, cc, ctrl_type in pending:
        label = "button" if ctrl_type == "click" else "knob"
        print(f"  [{cc:>3}]  Hover over  {name} ({label}) ...", end="", flush=True)
        for i in range(3, 0, -1):
            print(f"  {i}", end="", flush=True)
            time.sleep(1)

        mx, my = get_mouse_pos()

        origin = get_window_origin(window_title)
        if not origin:
            print("\n       Window lost — aborting.")
            sys.exit(1)
        win_x, win_y = origin

        offset_x = mx - win_x
        offset_y = my - win_y
        existing_by_cc[cc] = {"name": name, "cc": cc, "type": ctrl_type,
                               "offset_x": offset_x, "offset_y": offset_y}
        print(f"  → ({offset_x}, {offset_y})")

    # ── Build and write config ─────────────────────────────────────────────────
    # Preserve CONTROLS order, fall back to existing entry for anything not captured
    controls_out = []
    for name, cc, ctrl_type in CONTROLS:
        if cc in existing_by_cc:
            controls_out.append(existing_by_cc[cc])

    config = {
        "window_title":       window_title,
        "scroll_sensitivity": SCROLL_SENSITIVITY,
        "controls":           controls_out,
    }

    os.makedirs("configs", exist_ok=True)
    if not output_path:
        output_path = f"configs/{title_to_slug(window_title)}.yaml"

    with open(output_path, "w") as f:
        yaml.dump(config, f, default_flow_style=False, sort_keys=False, allow_unicode=True)

    print(f"\nSaved {len(controls_out)} controls to {output_path}")


if __name__ == "__main__":
    main()
