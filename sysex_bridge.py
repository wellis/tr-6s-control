#!/usr/bin/env python3
"""
sysex_bridge.py - MIDI CC → TR-6S bridge with direct SysEx support.

Supports three control types:
  sysex  — sends Roland DT1 SysEx directly to the TR-6S (no UI dependency)
  scroll — sends scroll events to a target app's knobs
  click  — sends a mouse click to a target app's button

Usage:
    python sysex_bridge.py configs/tr-editor.yaml
    python sysex_bridge.py configs/tr-editor.yaml --port 2     # force MIDI input port index
    python sysex_bridge.py configs/tr-editor.yaml --list-ports # list all MIDI ports and exit
"""

import sys
import time
import threading
import argparse
import yaml
import rtmidi


# ── Roland SysEx helpers ──────────────────────────────────────────────────────

SYSEX_HEADER  = [0xF0, 0x41, 0x10, 0x00, 0x00, 0x00, 0x6D, 0x12]
SYSEX_RQ1_HDR = [0xF0, 0x41, 0x10, 0x00, 0x00, 0x00, 0x6D, 0x11]
KIT_ADDR      = [0x01, 0x00, 0x00, 0x00]
PATTERN_ADDR  = [0x01, 0x00, 0x00, 0x01]


def roland_checksum(addr_and_data):
    return (128 - sum(addr_and_data) % 128) % 128


def send_sysex(midi_out, address, value):
    hi      = (value >> 4) & 0x0F
    lo      = value & 0x0F
    payload = list(address) + [hi, lo]
    midi_out.send_message(SYSEX_HEADER + payload + [roland_checksum(payload), 0xF7])


def send_rq1(midi_out, address, size=1):
    """Send a Roland RQ1 (data request) SysEx message."""
    payload = list(address) + [0x00, 0x00, 0x00, size]
    midi_out.send_message(SYSEX_RQ1_HDR + payload + [roland_checksum(payload), 0xF7])


def pattern_to_prefix(p):
    """Convert a pattern byte (0–127) to the two-byte A3 A2 address prefix.

    From the SysEx spec: A3 = p//8 + 0x20, A2 = (p%8) * 0x10
    e.g. pattern 0 → [0x20, 0x00], pattern 1 → [0x20, 0x10], pattern 127 → [0x2F, 0x70]
    """
    return [(p // 8) + 0x20, (p % 8) * 0x10]


def resolve_address(ctrl, kit, pattern):
    """Build the 4-byte SysEx address for a control.

    Kit-level  (default): substitute None placeholders with kit byte.
    Pattern-level:        prepend A3 A2 derived from pattern; ctrl has only [A1, A0].
    Returns None if the required context (kit/pattern) is not yet known.
    """
    if ctrl.get("address_type") == "pattern":
        if pattern is None:
            return None
        return pattern_to_prefix(pattern) + list(ctrl["sysex_address"])
    else:
        if kit is None:
            return None
        return [kit if b is None else b for b in ctrl["sysex_address"]]


def read_scalar(tr6s_in, midi_out, addr, timeout=2.0):
    """Send RQ1 for a 1-byte value at *addr* and return it, or None on timeout.

    Must be called before any callback is set on tr6s_in.
    """
    send_rq1(midi_out, addr, 1)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = tr6s_in.get_message()
        if result:
            msg, _ = result
            if (len(msg) >= 14
                    and msg[0] == 0xF0
                    and msg[7] == 0x12
                    and list(msg[8:12]) == addr):
                return msg[12]
        time.sleep(0.005)
    return None


def read_sysex_values(tr6s_in, midi_out, controls, kit, pattern, timeout_each=0.5):
    """Query the TR-6S for the current value of every sysex control.

    Sends one RQ1 at a time and waits for the matching DT1 before moving on.
    Returns a {cc: value} dict.  Controls whose address cannot be resolved
    (unknown kit/pattern) are skipped.
    Must be called before any callback is set on tr6s_in.
    """
    results = {}
    for ctrl in controls:
        if ctrl.get("type") != "sysex":
            continue
        cc   = ctrl["cc"]
        addr = resolve_address(ctrl, kit, pattern)
        if addr is None:
            continue
        send_rq1(midi_out, addr, 2)
        deadline = time.monotonic() + timeout_each
        while time.monotonic() < deadline:
            result = tr6s_in.get_message()
            if result:
                msg, _ = result
                if (len(msg) >= 15
                        and msg[0] == 0xF0
                        and msg[7] == 0x12
                        and list(msg[8:12]) == addr):
                    results[cc] = (msg[12] << 4) | msg[13]
                    break
            time.sleep(0.005)
    return results


# ── MIDI helpers ──────────────────────────────────────────────────────────────

def decode_relative(value):
    """2's-complement relative encoding: 65–127 → positive, 1–63 → negative."""
    return value - 128 if value > 64 else value


def find_port(midi_obj, keyword):
    """Return the index of the first port whose name contains *keyword*."""
    for i, name in enumerate(midi_obj.get_ports()):
        if keyword.upper() in name.upper():
            return i
    return None


# ── Main ──────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(description="MIDI CC → TR-6S bridge")
    parser.add_argument("config", help="Path to a YAML config file")
    parser.add_argument("--port",       type=int, default=None, help="Force MIDI input port index")
    parser.add_argument("--list-ports", action="store_true",    help="List MIDI ports and exit")
    parser.add_argument("--verbose",    action="store_true",    help="Print each SysEx message sent")
    args = parser.parse_args()

    midi_in   = rtmidi.MidiIn()
    midi_out  = rtmidi.MidiOut()
    tr6s_in   = rtmidi.MidiIn()
    in_ports  = midi_in.get_ports()
    out_ports = midi_out.get_ports()

    if args.list_ports:
        print("MIDI input ports:")
        for i, name in enumerate(in_ports):
            print(f"  {i}: {name}")
        print("MIDI output ports:")
        for i, name in enumerate(out_ports):
            print(f"  {i}: {name}")
        sys.exit(0)

    # ── Load config ────────────────────────────────────────────────────────────
    with open(args.config) as f:
        config = yaml.safe_load(f)

    cc_map = {ctrl["cc"]: ctrl for ctrl in config["controls"]}

    # ── Open MIDI input (BCR2000) ──────────────────────────────────────────────
    if not in_ports:
        print("No MIDI input ports found.")
        sys.exit(1)

    if args.port is not None:
        in_index = args.port
    else:
        in_index = find_port(midi_in, "BCR")
        if in_index is None:
            print("BCR2000 not found. Available input ports:")
            for i, name in enumerate(in_ports):
                print(f"  {i}: {name}")
            print("\nRe-run with --port <index> to choose manually.")
            sys.exit(1)

    midi_in.open_port(in_index)

    # ── Open MIDI output (TR-6S) — needed only for sysex controls ─────────────
    out_keyword = config.get("midi_output", "TR-6S")
    out_index   = find_port(midi_out, out_keyword)
    if out_index is not None:
        midi_out.open_port(out_index)
        print(f"MIDI in   : {in_ports[in_index]}")
        print(f"MIDI out  : {out_ports[out_index]}")
    else:
        midi_out = None
        print(f"MIDI in   : {in_ports[in_index]}")
        print(f"MIDI out  : '{out_keyword}' not found — SysEx controls disabled")

    # ── Open MIDI input from TR-6S — RQ1 responses, kit/pattern tracking ───────
    current_kit     = [None]   # mutable so closures can update them
    current_pattern = [None]
    tr6s_in_index   = find_port(tr6s_in, out_keyword)
    if tr6s_in_index is not None and midi_out is not None:
        tr6s_in.ignore_types(sysex=False, timing=True, active_sense=True)
        tr6s_in.open_port(tr6s_in_index)
        kit = read_scalar(tr6s_in, midi_out, KIT_ADDR)
        pat = read_scalar(tr6s_in, midi_out, PATTERN_ADDR)
        if kit is not None:
            current_kit[0] = kit
            print(f"Current kit    : {kit} (0x{kit:02X})")
        else:
            print("Warning: kit query timed out")
        if pat is not None:
            current_pattern[0] = pat
            print(f"Current pattern: {pat}")
        else:
            print("Warning: pattern query timed out")
    else:
        tr6s_in = None
        if midi_out is not None:
            print(f"Warning: TR-6S input not found — kit/pattern tracking disabled")

    print(f"Controls  : {len(cc_map)}")
    print("Press Ctrl+C to stop.\n")

    # ── Value state for SysEx controls ─────────────────────────────────────────
    # Seed from value_default first, then overwrite with live values from TR-6S.
    verbose     = args.verbose
    value_state = {
        ctrl["cc"]: ctrl.get("value_default", 0)
        for ctrl in config["controls"]
        if ctrl.get("type") == "sysex"
    }
    if tr6s_in is not None and current_kit[0] is not None:
        live = read_sysex_values(tr6s_in, midi_out, config["controls"],
                                 current_kit[0], current_pattern[0])
        value_state.update(live)
        print(f"Read back {len(live)} live values from TR-6S")

    # Event set by the TR-6S listener when kit or pattern changes.
    needs_refresh = threading.Event()

    # ── TR-6S kit/pattern-change listener ─────────────────────────────────────
    def on_tr6s_message(message, _):
        msg = message[0]
        if len(msg) < 14 or msg[0] != 0xF0 or msg[7] != 0x12:
            return
        addr = list(msg[8:12])
        if addr == KIT_ADDR:
            new_kit = msg[12]
            if new_kit != current_kit[0]:
                current_kit[0] = new_kit
                print(f"Kit changed → {new_kit} (0x{new_kit:02X})", flush=True)
                needs_refresh.set()
        elif addr == PATTERN_ADDR:
            new_pat = msg[12]
            if new_pat != current_pattern[0]:
                current_pattern[0] = new_pat
                print(f"Pattern changed → {new_pat}", flush=True)
                needs_refresh.set()

    if tr6s_in is not None:
        tr6s_in.set_callback(on_tr6s_message)

    # ── MIDI callback ──────────────────────────────────────────────────────────
    def on_message(message, _):
        msg = message[0]
        if len(msg) < 3:
            return
        status, cc, value = msg[0], msg[1], msg[2]

        if (status & 0xF0) != 0xB0:
            return
        if cc not in cc_map:
            return

        ctrl      = cc_map[cc]
        ctrl_type = ctrl.get("type", "scroll")

        if ctrl_type == "sysex":
            if midi_out is None:
                return
            addr = resolve_address(ctrl, current_kit[0], current_pattern[0])
            if addr is None:
                if verbose:
                    print(f"  SysEx  {ctrl['name']:20s}  skipped — kit/pattern unknown", flush=True)
                return
            delta = decode_relative(value)
            if delta == 0:
                return
            current = value_state[cc]
            new_val = max(ctrl.get("value_min", 0),
                          min(ctrl.get("value_max", 255), current + delta))
            if new_val == current:
                return
            value_state[cc] = new_val
            send_sysex(midi_out, addr, new_val)
            if verbose:
                addr_str = " ".join(f"{b:02X}" for b in addr)
                print(f"  SysEx  {ctrl['name']:20s}  addr={addr_str}  val={new_val}", flush=True)

    midi_in.set_callback(on_message)

    # ── Run until interrupted ──────────────────────────────────────────────────
    try:
        while True:
            if needs_refresh.is_set() and tr6s_in is not None:
                needs_refresh.clear()
                # Temporarily suspend the callback so we can poll get_message()
                tr6s_in.cancel_callback()
                live = read_sysex_values(tr6s_in, midi_out, config["controls"],
                                         current_kit[0], current_pattern[0])
                value_state.update(live)
                print(f"Refreshed {len(live)} values (kit={current_kit[0]}, pattern={current_pattern[0]})",
                      flush=True)
                tr6s_in.set_callback(on_tr6s_message)
            time.sleep(0.1)
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        midi_in.close_port()
        if tr6s_in:
            tr6s_in.close_port()
        if midi_out:
            midi_out.close_port()


if __name__ == "__main__":
    main()
