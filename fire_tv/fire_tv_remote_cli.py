#!/usr/bin/env python3
"""
Amazon Fire TV (Android-based Fire OS) Raspberry Pi Pico BLE Remote CLI.

NOTE: Intended for older Android-based Fire OS devices (e.g., Fire TV Cube / older
Fire TV Sticks), NOT Amazon's newer Linux-based Vega OS.

Supports both interactive terminal remote control and scripted one-shot key commands
against a Raspberry Pi Pico W / Pico 2 W running ``fire_tv/FireRemote_pico_w.uf2`` or ``FireRemote_pico_2w.uf2``.

Examples:
    # Interactive remote control (auto-detects connected Pico):
    python3 fire_tv/fire_tv_remote_cli.py

    # Interactive mode with live Pico serial telemetry & response latency:
    python3 fire_tv/fire_tv_remote_cli.py --debug

    # One-shot key tap or sequence:
    python3 fire_tv/fire_tv_remote_cli.py --key home
    python3 fire_tv/fire_tv_remote_cli.py --keys home down right select --delay 0.6

    # Timed long-press (hold key for 1500 ms):
    python3 fire_tv/fire_tv_remote_cli.py --hold home 1500

    # EEPROM MAC filter management / wake / health / list keys:
    python3 fire_tv/fire_tv_remote_cli.py --allow-mac AA:BB:CC:DD:EE:FF
    python3 fire_tv/fire_tv_remote_cli.py --list-mac
    python3 fire_tv/fire_tv_remote_cli.py --clear-mac
    python3 fire_tv/fire_tv_remote_cli.py --wake
    python3 fire_tv/fire_tv_remote_cli.py --health
    python3 fire_tv/fire_tv_remote_cli.py --list-keys
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Dict

# Ensure repo root is on sys.path when invoked directly
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from pico_remote import (
    FireTvRemote,
    find_pico_serial_port,
    list_pico_serial_ports,
    run_interactive_session,
)

# Mapping of raw terminal bytes -> FireRemote firmware command tokens
INTERACTIVE_KEY_MAP: Dict[bytes, str] = {
    b"\x1b[A": "u",  # Up Arrow
    b"\x1b[B": "d",  # Down Arrow
    b"\x1b[D": "l",  # Left Arrow
    b"\x1b[C": "r",  # Right Arrow
    b"\r": "s",      # Enter -> SELECT (DPAD_CENTER)
    b"\n": "s",      # Enter -> SELECT (DPAD_CENTER)
    b" ": "s",       # Space -> SELECT (DPAD_CENTER)
    b"\x7f": "b",    # Backspace -> BACK
    b"\x1b": "b",    # Esc -> BACK
    b"u": "u",
    b"U": "u",
    b"w": "u",       # WASD navigation
    b"W": "u",
    b"d": "d",
    b"D": "d",
    b"l": "l",
    b"L": "l",
    b"a": "l",
    b"A": "l",
    b"r": "r",
    b"R": "r",
    b"s": "s",
    b"S": "s",
    b"e": "e",       # Hardware Enter (KEY_RETURN)
    b"E": "e",
    b"b": "b",
    b"B": "b",
    b"h": "h",       # Home (KEY_AC_HOME)
    b"H": "h",
    b"n": "n",       # Menu (0x0040)
    b"N": "n",
    b"+": "+",       # Volume Up
    b"=": "+",
    b"-": "-",       # Volume Down
    b"_": "-",
    b"m": "m",       # Mute
    b"M": "m",
    b"p": "p",       # Play / Pause
    b"P": "p",
    b">": ">",       # Fast Forward (0x00B3)
    b"f": ">",
    b"F": ">",
    b"<": "<",       # Rewind (0x00B4)
    b"j": "<",
    b"J": "<",
    b"o": "o",       # Power / Wake
    b"O": "o",
    b"k": "o",
    b"K": "o",
    b"!": "!",       # Soft Reboot Pico
}

KEY_LABELS: Dict[str, str] = {
    "u": "UP",
    "d": "DOWN",
    "l": "LEFT",
    "r": "RIGHT",
    "s": "SELECT / OK (0x0041)",
    "e": "HARDWARE ENTER (KEY_RETURN)",
    "b": "BACK (0x0224)",
    "h": "HOME (0x0223)",
    "n": "MENU (0x0040)",
    "+": "VOL+",
    "-": "VOL-",
    "m": "MUTE",
    "p": "PLAY / PAUSE",
    ">": "FAST FORWARD (0x00B3)",
    "<": "REWIND (0x00B4)",
    "o": "POWER / WAKE (0x0030)",
    "!": "SOFT REBOOT PICO",
}


def print_controls() -> None:
    """Print interactive terminal controls (safe in raw TTY mode)."""
    sys.stdout.write(
        "\r\n"
        "Amazon Fire TV (Android-based Fire OS) Remote Controls:\r\n"
        "  [Arrow Keys] or [u/d/l/r] : Navigate (UP / DOWN / LEFT / RIGHT)\r\n"
        "  [Enter] / [Space] / [s]   : Select / OK (DPAD_CENTER)\r\n"
        "  [e]                       : Hardware Enter (KEY_RETURN)\r\n"
        "  [Backspace] / [Esc] / [b] : Back\r\n"
        "  [h]                       : Home\r\n"
        "  [n]                       : Menu\r\n"
        "  [+] / [-] / [m]           : Volume Up / Down / Mute\r\n"
        "  [p] / [>] or [f] / [<] or [j] : Play-Pause / Fast Forward / Rewind\r\n"
        "  [o] or [k]                : Power / Wake\r\n"
        "  [!]                       : Soft Reboot Pico\r\n"
        "  [?]                       : Show this menu\r\n"
        "  [Ctrl+C]                  : Exit\r\n\r\n"
    )
    sys.stdout.flush()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Amazon Fire TV (Android-based Fire OS only — not Vega OS) Pico BLE Remote CLI"
    )
    parser.add_argument(
        "--port",
        "-p",
        default=None,
        help="Pico USB-CDC serial port (default: auto-detect RP2040/RP2350 or PICO_PORT env var)",
    )
    parser.add_argument(
        "--unique-id",
        default=None,
        help="Optional USB serial number to select a specific Pico board",
    )
    parser.add_argument(
        "--baud",
        type=int,
        default=115200,
        help="USB-CDC serial baud rate (default: 115200)",
    )
    parser.add_argument(
        "--key",
        "-k",
        default=None,
        help="Send a single remote key (e.g. home, menu, select, enter, back, up, down, power)",
    )
    parser.add_argument(
        "--keys",
        nargs="+",
        default=None,
        help="Send a sequence of keys (e.g. --keys home down down select)",
    )
    parser.add_argument(
        "--hold",
        nargs=2,
        metavar=("KEY", "HOLD_MS"),
        default=None,
        help="Press and hold KEY for HOLD_MS milliseconds (1..60000), e.g. --hold home 1500",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=0.5,
        help="Delay in seconds between keys for --keys (default: 0.5)",
    )
    parser.add_argument(
        "--wake",
        action="store_true",
        help="Re-trigger BLE advertising (no-op if already connected)",
    )
    parser.add_argument(
        "--reboot",
        action="store_true",
        help="Trigger a soft reboot (rp2040.reboot()) on the connected Pico",
    )
    parser.add_argument(
        "--allow-mac",
        metavar="MAC",
        default=None,
        help="Save allowed target device MAC to EEPROM (e.g. AA:BB:CC:DD:EE:FF)",
    )
    parser.add_argument(
        "--clear-mac",
        action="store_true",
        help="Clear allowed MAC filter from EEPROM (open pairing mode)",
    )
    parser.add_argument(
        "--list-mac",
        action="store_true",
        help="Show currently configured allowed MAC in EEPROM",
    )
    parser.add_argument(
        "--bonded-mac",
        action="store_true",
        help="Show currently bonded device MAC",
    )
    parser.add_argument(
        "--health",
        action="store_true",
        help="Check whether a Pico serial port is present and responsive",
    )
    parser.add_argument(
        "--list-keys",
        action="store_true",
        help="List all supported key names and firmware serial tokens, then exit",
    )
    parser.add_argument(
        "--list-ports",
        action="store_true",
        help="List detected Raspberry Pi Pico USB-CDC serial ports, then exit",
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        help="Print live Pico serial responses and latency",
    )
    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.list_keys:
        remote = FireTvRemote(port="loop://")
        print("Supported Amazon Fire TV (Android-based Fire OS) remote keys:")
        by_token: Dict[str, list] = {}
        for alias, token in sorted(remote.command_map.items()):
            by_token.setdefault(token, []).append(alias)
        for token, aliases in sorted(by_token.items()):
            label = KEY_LABELS.get(token, "")
            print(f"  {token:<3}  {label:<28} aliases: {', '.join(aliases)}")
        return 0

    if args.list_ports:
        ports = list_pico_serial_ports()
        if not ports:
            print("No Raspberry Pi Pico USB-CDC serial ports detected (VID 0x2E8A).")
        else:
            print("Detected Raspberry Pi Pico serial ports:")
            for info in ports:
                print(
                    f"  {info['device']}  serial={info['serial_number'] or 'n/a'}  "
                    f"desc={info['description'] or 'n/a'}"
                )
        return 0

    allow_fallback = args.port is None
    port = find_pico_serial_port(
        requested_port=args.port,
        unique_id=args.unique_id,
        allow_fallback=allow_fallback,
    )

    if args.health:
        remote = FireTvRemote(port=port or "", baud=args.baud, unique_id=args.unique_id)
        ok = remote.health_check()
        if ok:
            print(f"[OK] Fire TV Pico remote reachable on {remote.port}")
            return 0
        print(f"[FAIL] Fire TV Pico remote not reachable (port={port or 'none detected'})")
        return 1

    if not port:
        print(
            "[ERROR] No Raspberry Pi Pico serial port found. "
            "Connect the Pico via USB, pass --port, or set PICO_PORT."
        )
        return 1

    # One-shot command mode
    has_one_shot = any(
        [
            args.key,
            args.keys,
            args.hold,
            args.wake,
            args.reboot,
            args.allow_mac,
            args.clear_mac,
            args.list_mac,
            args.bonded_mac,
        ]
    )
    if has_one_shot:
        try:
            with FireTvRemote(port=port, baud=args.baud, unique_id=args.unique_id) as remote:
                if args.allow_mac:
                    resp = remote.set_allowed_mac(args.allow_mac)
                    print(resp or f"Allowed MAC set on {remote.port}")
                if args.clear_mac:
                    resp = remote.clear_allowed_mac()
                    print(resp or f"Allowed MAC cleared on {remote.port}")
                if args.list_mac:
                    resp = remote.get_allowed_mac()
                    print(resp or "ALLOWED: (no response)")
                if args.bonded_mac:
                    resp = remote.get_bonded_mac()
                    print(resp or "BONDED: (no response)")
                if args.wake:
                    out = remote.wake_advertising()
                    print(f"Wake sent on {remote.port}." + (f" Response: {out}" if out else ""))
                if args.key:
                    remote.send_key(args.key)
                    print(f"Sent key '{args.key}' -> '{remote.resolve_key_command(args.key)}' on {remote.port}")
                    if args.debug:
                        time.sleep(0.1)
                        out = remote.read_all()
                        if out:
                            print(out)
                if args.keys:
                    remote.send_keys(args.keys, delay_between=args.delay)
                    print(f"Sent {len(args.keys)} keys ({', '.join(args.keys)}) on {remote.port}")
                    if args.debug:
                        time.sleep(0.1)
                        out = remote.read_all()
                        if out:
                            print(out)
                if args.hold:
                    key_name, ms_str = args.hold
                    hold_ms = int(ms_str)
                    remote.hold_key(key_name, hold_ms=hold_ms)
                    print(f"Held key '{key_name}' for {hold_ms} ms on {remote.port}")
                    if args.debug:
                        time.sleep(0.1)
                        out = remote.read_all()
                        if out:
                            print(out)
                if args.reboot:
                    remote.soft_reboot()
                    print(f"Soft reboot triggered on {port}")
            return 0
        except Exception as exc:
            print(f"[ERROR] {exc}")
            return 1

    # Interactive mode
    remote = FireTvRemote(port=port, baud=args.baud, unique_id=args.unique_id)
    return run_interactive_session(
        remote=remote,
        title="FIRE TV (Fire OS) — PICO BLE REMOTE CLI",
        key_map=INTERACTIVE_KEY_MAP,
        key_labels=KEY_LABELS,
        print_controls_fn=print_controls,
        connected_msg="Fire TV bonded and ready.",
        disconnected_msg="Re-advertising Fire TV Remote...",
        exit_msg="Exiting Fire TV remote CLI.",
        debug=args.debug,
    )


if __name__ == "__main__":
    sys.exit(main())
