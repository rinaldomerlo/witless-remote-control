#!/usr/bin/env python3
"""
Manhattan Aero (TiVo OS) Raspberry Pi Pico BLE Remote CLI.

Supports both interactive terminal remote control and scripted one-shot key commands
against a Raspberry Pi Pico W / Pico 2 W running ``manhattan_aero/ManhattanAeroRemote_pico_w.uf2`` or ``ManhattanAeroRemote_pico_2w.uf2``.

Examples:
    # Interactive remote control (auto-detects connected Pico):
    python3 manhattan_aero/manhattan_aero_remote_cli.py

    # Interactive mode with live Pico serial telemetry & response latency:
    python3 manhattan_aero/manhattan_aero_remote_cli.py --debug

    # One-shot key tap or sequence:
    python3 manhattan_aero/manhattan_aero_remote_cli.py --key home
    python3 manhattan_aero/manhattan_aero_remote_cli.py --keys guide down down select --delay 0.6

    # Timed long-press (hold key for 1500 ms):
    python3 manhattan_aero/manhattan_aero_remote_cli.py --hold power 1500

    # Re-trigger Witless RCU BLE advertising / check health / list keys:
    python3 manhattan_aero/manhattan_aero_remote_cli.py --wake
    python3 manhattan_aero/manhattan_aero_remote_cli.py --health
    python3 manhattan_aero/manhattan_aero_remote_cli.py --list-keys
"""

from __future__ import annotations

import argparse
import os
import sys
import time
from typing import Dict

# Ensure project root is on sys.path when invoked directly
ROOT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT_DIR not in sys.path:
    sys.path.insert(0, ROOT_DIR)

from pico_remote import (
    ManhattanAeroRemote,
    find_pico_serial_port,
    list_pico_serial_ports,
    run_interactive_session,
)

# Mapping of raw terminal bytes -> ManhattanAeroRemote firmware command tokens
INTERACTIVE_KEY_MAP: Dict[bytes, str] = {
    b"\x1b[A": "u",  # Up Arrow
    b"\x1b[B": "d",  # Down Arrow
    b"\x1b[D": "l",  # Left Arrow
    b"\x1b[C": "r",  # Right Arrow
    b"\r": "s",      # Enter -> SELECT
    b"\n": "s",      # Enter -> SELECT
    b" ": "s",       # Space -> SELECT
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
    b"b": "b",
    b"B": "b",
    b"h": "h",       # Home / TiVo Dashboard (0x0040)
    b"H": "h",
    b"t": "h",
    b"T": "h",
    b"g": "g",       # EPG Guide (0x0223)
    b"G": "g",
    b"n": "n",       # Menu (0x0040)
    b"N": "n",
    b"i": "i",       # Info (0x0209)
    b"I": "i",
    b"+": "+",       # Volume Up
    b"=": "+",
    b"-": "-",       # Volume Down
    b"_": "-",
    b"m": "m",       # Mute
    b"M": "m",
    b"p": "p",       # Play / Pause
    b"P": "p",
    b">": ">",       # Fast Forward
    b"<": "<",       # Rewind
    b"o": "o",       # Power / Standby
    b"O": "o",
    b"!": "!",       # Soft Reboot Pico
}

KEY_LABELS: Dict[str, str] = {
    "u": "UP",
    "d": "DOWN",
    "l": "LEFT",
    "r": "RIGHT",
    "s": "SELECT / OK (0x0041)",
    "b": "BACK (0x0224)",
    "h": "HOME / TIVO (0x0040)",
    "g": "GUIDE / EPG (0x0223)",
    "n": "MENU (0x0040)",
    "i": "INFO (0x0209)",
    "+": "VOL+",
    "-": "VOL-",
    "m": "MUTE",
    "p": "PLAY / PAUSE",
    ">": "FAST FORWARD (0x00B3)",
    "<": "REWIND (0x00B4)",
    "o": "POWER (0x0030)",
    "!": "SOFT REBOOT PICO",
}


def print_controls() -> None:
    """Print interactive terminal controls (safe in raw TTY mode)."""
    sys.stdout.write(
        "\r\n"
        "Manhattan Aero (TiVo OS) Remote Controls:\r\n"
        "  [Arrow Keys] or [u/d/l/r] : Navigate (UP / DOWN / LEFT / RIGHT)\r\n"
        "  [Enter] / [Space] / [s]   : Select / OK\r\n"
        "  [Backspace] / [Esc] / [b] : Back\r\n"
        "  [h] or [t]                : Home / TiVo Dashboard\r\n"
        "  [g]                       : EPG Guide\r\n"
        "  [n]                       : Menu\r\n"
        "  [i]                       : Info\r\n"
        "  [+] / [-] / [m]           : Volume Up / Down / Mute\r\n"
        "  [p] / [>] / [<]           : Play-Pause / Fast Forward / Rewind\r\n"
        "  [o]                       : Power / Standby\r\n"
        "  [!]                       : Soft Reboot Pico\r\n"
        "  [?]                       : Show this menu\r\n"
        "  [Ctrl+C]                  : Exit\r\n\r\n"
    )
    sys.stdout.flush()


def run_interactive(port: str, baud: int = 115200, debug: bool = False) -> int:
    """Launch an interactive remote session over USB-CDC serial."""
    remote = ManhattanAeroRemote(port=port, baud=baud)
    return run_interactive_session(
        remote=remote,
        title="MANHATTAN AERO (TiVo OS) — PICO BLE REMOTE CLI",
        key_map=INTERACTIVE_KEY_MAP,
        key_labels=KEY_LABELS,
        print_controls_fn=print_controls,
        connected_msg="TiVo OS bonded and ready.",
        disconnected_msg="Re-advertising Witless RCU...",
        exit_msg="Exiting Manhattan remote CLI.",
        debug=debug,
    )


def build_parser() -> argparse.ArgumentParser:
    default_baud = 115200
    default_delay = 0.5

    parser = argparse.ArgumentParser(
        description="Manhattan Aero (TiVo OS) Raspberry Pi Pico BLE Remote CLI"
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
        default=default_baud,
        help=f"USB-CDC serial baud rate (default: {default_baud})",
    )
    parser.add_argument(
        "--key",
        "-k",
        default=None,
        help="Send a single remote key (e.g. home, guide, select, back, up, down, power)",
    )
    parser.add_argument(
        "--keys",
        nargs="+",
        default=None,
        help="Send a sequence of keys (e.g. --keys guide down down select)",
    )
    parser.add_argument(
        "--hold",
        nargs=2,
        metavar=("KEY", "HOLD_MS"),
        default=None,
        help="Press and hold KEY for HOLD_MS milliseconds (1..60000), e.g. --hold power 1500",
    )
    parser.add_argument(
        "--delay",
        type=float,
        default=default_delay,
        help=f"Delay in seconds between keys for --keys (default: {default_delay})",
    )
    parser.add_argument(
        "--wake",
        action="store_true",
        help="Wake Witless RCU BLE advertising (no-op if already connected)",
    )
    parser.add_argument(
        "--reboot",
        action="store_true",
        help="Trigger a soft reboot (rp2040.reboot()) on the connected Pico",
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
        remote = ManhattanAeroRemote(port="loop://")
        print("Supported Manhattan Aero (TiVo OS) remote keys:")
        by_token: Dict[str, list] = {}
        for alias, token in sorted(remote.command_map.items()):
            by_token.setdefault(token, []).append(alias)
        for token, aliases in sorted(by_token.items()):
            label = KEY_LABELS.get(token, "")
            print(f"  {token:<3}  {label:<24} aliases: {', '.join(aliases)}")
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
        remote = ManhattanAeroRemote(port=port or "", baud=args.baud, unique_id=args.unique_id)
        ok = remote.health_check()
        if ok:
            print(f"[OK] Manhattan Pico remote reachable on {remote.port}")
            return 0
        print(f"[FAIL] Manhattan Pico remote not reachable (port={port or 'none detected'})")
        return 1

    if not port:
        print(
            "[ERROR] No Raspberry Pi Pico serial port found. "
            "Connect the Pico via USB, pass --port, or set PICO_PORT."
        )
        return 1

    # One-shot command mode
    if args.key or args.keys or args.hold or args.wake or args.reboot:
        try:
            with ManhattanAeroRemote(port=port, baud=args.baud, unique_id=args.unique_id) as remote:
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
    return run_interactive(port=port, baud=args.baud, debug=args.debug)


if __name__ == "__main__":
    sys.exit(main())
