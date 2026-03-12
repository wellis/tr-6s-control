#!/usr/bin/env python3
"""
scroll_test.py - Validate that scroll events reach TR Editor knobs.

Hovers to the current mouse position and fires scroll events so you
can confirm both direction and sensitivity before running the full bridge.

Usage:
    python scroll_test.py           # scrolls +3 then -3 at current cursor pos
    python scroll_test.py 5         # custom delta
    python scroll_test.py 5 3       # delta=5, repeat=3 times with 0.5s gap
"""

import sys
import time
import Quartz


def get_mouse_pos():
    event = Quartz.CGEventCreate(None)
    pos   = Quartz.CGEventGetLocation(event)
    return int(pos.x), int(pos.y)


def scroll_at(x, y, delta):
    event = Quartz.CGEventCreateScrollWheelEvent(
        None, Quartz.kCGScrollEventUnitLine, 1, delta
    )
    Quartz.CGEventSetLocation(event, Quartz.CGPoint(x, y))
    Quartz.CGEventPost(Quartz.kCGHIDEventTap, event)


def main():
    delta  = int(sys.argv[1]) if len(sys.argv) > 1 else 3
    repeat = int(sys.argv[2]) if len(sys.argv) > 2 else 1

    print("Position your cursor over a TR Editor knob.")
    print("Firing in 3 seconds — don't move the mouse...\n")
    time.sleep(3)

    x, y = get_mouse_pos()
    print(f"Mouse at ({x}, {y})")

    print(f"Scrolling +{delta} × {repeat}...")
    for _ in range(repeat):
        scroll_at(x, y, delta)
        time.sleep(0.5)

    time.sleep(1)

    print(f"Scrolling -{delta} × {repeat} (should reverse)...")
    for _ in range(repeat):
        scroll_at(x, y, -delta)
        time.sleep(0.5)

    print("Done. If the knob moved both ways, scroll events are working.")


if __name__ == "__main__":
    main()
