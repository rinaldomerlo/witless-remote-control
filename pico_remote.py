"""
Standalone Raspberry Pi Pico W / Pico 2 W BLE HID Remote Controller library.

Communicates over USB-CDC serial (115200 baud, newline-delimited commands) with a
Raspberry Pi Pico W (RP2040) or Pico 2 W (RP2350) running one of the firmwares in
this repository:

  - ``manhattan_aero/ManhattanAeroRemote_pico_w.uf2`` / ``ManhattanAeroRemote_pico_2w.uf2`` -> :class:`ManhattanAeroRemote`
  - ``android_tv/AndroidRemote_pico_w.uf2`` / ``AndroidRemote_pico_2w.uf2`` -> :class:`AndroidTvRemote`
  - ``fire_tv/FireRemote_pico_w.uf2`` / ``FireRemote_pico_2w.uf2`` -> :class:`FireTvRemote` (Android-based Fire OS only, not Vega OS)
"""

from __future__ import annotations

import glob
import logging
import os
import re
import select
import sys
import time
from typing import Callable, Dict, Iterable, List, Optional, Tuple, Union

try:
    import serial
    import serial.tools.list_ports
except ImportError:  # pragma: no cover - handled gracefully when pyserial is absent
    serial = None  # type: ignore[assignment]

logger = logging.getLogger(__name__)

# Official Raspberry Pi USB Vendor ID (RP2040 & RP2350 CDC-ACM)
RASPBERRY_PI_USB_VID = 0x2E8A

# Firmware-enforced bounds for H <key> <holdMs>
MIN_HOLD_MS = 1
MAX_HOLD_MS = 60000

_WIN_COM_RE = re.compile(r"^(\\\\\.\\)?COM\d+$", re.IGNORECASE)


def _require_pyserial():
    if serial is None:
        raise RuntimeError(
            "pyserial is required for Pico BLE remote control. "
            "Install it with: pip install pyserial"
        )
    return serial


def _port_exists(port: str) -> bool:
    """Return True if *port* looks present on POSIX, Windows COM, or pyserial loop://."""
    if not port:
        return False
    if port.startswith("loop://"):
        return True
    if os.path.exists(port):
        return True
    if sys.platform == "win32" or _WIN_COM_RE.match(port):
        if serial is not None:
            try:
                available = {p.device.upper() for p in serial.tools.list_ports.comports()}
                normalized = port.upper().removeprefix("\\\\.\\")
                if normalized in available or port.upper() in available:
                    return True
            except Exception:
                pass
        # Allow explicit COM port names on Windows even if enumeration failed
        if sys.platform == "win32" and _WIN_COM_RE.match(port):
            return True
    return False


def list_pico_serial_ports() -> List[Dict[str, str]]:
    """Return metadata for connected Raspberry Pi Pico USB-CDC serial ports."""
    ports_info: List[Dict[str, str]] = []
    if serial is not None:
        try:
            for p in serial.tools.list_ports.comports():
                if p.vid == RASPBERRY_PI_USB_VID:
                    ports_info.append(
                        {
                            "device": str(p.device),
                            "serial_number": str(p.serial_number or ""),
                            "description": str(p.description or ""),
                            "hwid": str(p.hwid or ""),
                        }
                    )
        except Exception as exc:
            logger.debug("serial.tools.list_ports scan failed: %s", exc)
    return ports_info


def find_pico_serial_port(
    requested_port: Optional[str] = None,
    unique_id: Optional[str] = None,
    allow_fallback: bool = True,
) -> Optional[str]:
    """
    Resolve the USB-CDC serial port for a connected Raspberry Pi Pico W / Pico 2 W.

    Resolution order:
      1. Explicit ``requested_port`` argument.
      2. ``PICO_PORT`` environment variable.
      3. USB serial-number match via ``unique_id``.
      4. First detected Raspberry Pi USB-CDC port (VID ``0x2E8A``).
      5. Platform device glob fallback (``/dev/ttyACM*`` on Linux, ``/dev/cu.usbmodem*`` on macOS).
    """
    if requested_port:
        if _port_exists(requested_port):
            return requested_port
        if not allow_fallback:
            return None

    env_port = os.environ.get("PICO_PORT", "").strip()
    if env_port and _port_exists(env_port):
        return env_port

    if not allow_fallback and requested_port:
        return None

    target_uid = (unique_id or "").strip()
    pico_ports = list_pico_serial_ports()

    if target_uid:
        for info in pico_ports:
            if info["serial_number"] and info["serial_number"].lower() == target_uid.lower():
                return info["device"]
        if not allow_fallback:
            return None

    if pico_ports:
        return pico_ports[0]["device"]

    # Fallback glob scan (Linux /dev/ttyACM* first, then macOS /dev/cu.usbmodem*)
    candidates = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/cu.usbmodem*"))
    if candidates:
        return candidates[0]

    return requested_port or None


def normalize_mac(mac: str) -> str:
    """Validate and strip separators from a MAC address, returning 12 uppercase hex chars."""
    cleaned = re.sub(r"[:\-\s]", "", mac.strip()).upper()
    if len(cleaned) != 12 or not re.fullmatch(r"[0-9A-F]{12}", cleaned):
        raise ValueError(
            f"Invalid MAC address {mac!r}: expected 12 hex characters (e.g. AABBCCDDEEFF or AA:BB:CC:DD:EE:FF)."
        )
    return cleaned


class BasePicoRemote:
    """Base USB-CDC serial controller for a Raspberry Pi Pico BLE HID remote."""

    DEFAULT_BLE_NAME: str = "Pico BLE Remote"
    SKETCH_PATH: str = ""

    BASE_COMMAND_MAP: Dict[str, str] = {
        "up": "u",
        "down": "d",
        "left": "l",
        "right": "r",
        "select": "s",
        "ok": "s",
        "dpad_center": "s",
        "back": "b",
        "esc": "b",
        "escape": "b",
        "home": "h",
        "power": "o",
        "wake": "o",
        "standby": "o",
        "vol_up": "+",
        "vol+": "+",
        "volup": "+",
        "volume_up": "+",
        "vol_down": "-",
        "vol-": "-",
        "voldown": "-",
        "volume_down": "-",
        "mute": "m",
        "play_pause": "p",
        "play": "p",
        "pause": "p",
        "reboot": "!",
    }

    DIRECT_CHARS: Tuple[str, ...] = (
        "u", "d", "l", "r", "s", "b", "h", "o", "+", "=", "-", "_", "m", "p", "!",
    )

    def __init__(
        self,
        port: Optional[str] = None,
        baud: int = 115200,
        timeout: float = 1.0,
        ble_name: Optional[str] = None,
        unique_id: Optional[str] = None,
        default_delay_after: float = 0.05,
        default_delay_between: float = 0.5,
        name: str = "PicoRemote",
    ):
        self.unique_id = unique_id or ""
        self.port = port or find_pico_serial_port(unique_id=self.unique_id) or ""
        self.baud = int(baud)
        self.timeout = float(timeout)
        self.default_delay_after = float(default_delay_after)
        self.default_delay_between = float(default_delay_between)
        self.ble_name = ble_name or self.DEFAULT_BLE_NAME
        self.name = name
        self._ser = None

    @property
    def command_map(self) -> Dict[str, str]:
        """Full key-alias -> serial command token map for this remote."""
        return dict(self.BASE_COMMAND_MAP)

    @property
    def direct_chars(self) -> Tuple[str, ...]:
        """Single-character serial tokens accepted directly."""
        return self.DIRECT_CHARS

    @property
    def is_connected(self) -> bool:
        return self._ser is not None and bool(getattr(self._ser, "is_open", False))

    def connect(self) -> None:
        """Open the USB-CDC serial connection to the Pico."""
        if self.is_connected:
            return
        ser_mod = _require_pyserial()
        target_port = self.port or find_pico_serial_port(unique_id=self.unique_id)
        if not target_port:
            raise RuntimeError(
                "No Raspberry Pi Pico serial port found. "
                "Connect the Pico via USB, pass --port, or set PICO_PORT."
            )
        self.port = target_port
        self._ser = ser_mod.Serial(self.port, self.baud, timeout=self.timeout)
        logger.debug("[%s] Connected to %s @ %d baud", self.name, self.port, self.baud)

    def disconnect(self) -> None:
        """Close the USB-CDC serial connection cleanly."""
        if self._ser is not None:
            try:
                self._ser.close()
            finally:
                self._ser = None
                logger.debug("[%s] Disconnected from %s", self.name, self.port)

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb) -> None:
        self.disconnect()

    def resolve_key_command(self, key: str) -> str:
        """Translate a human-friendly key name or single-char command to its firmware token."""
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"Key must be a non-empty string, got {key!r}")

        raw = key.strip()
        cmap = self.command_map
        lower = raw.lower()
        if lower in cmap:
            return cmap[lower]

        if len(raw) == 1 and (raw in self.direct_chars or lower in self.direct_chars):
            return raw if raw in self.direct_chars else lower

        valid_names = ", ".join(sorted(cmap.keys()))
        raise ValueError(
            f"Unknown key {key!r} for {self.__class__.__name__}. Valid keys: {valid_names}"
        )

    def send_raw(self, data: Union[bytes, str]) -> None:
        """Write raw bytes or UTF-8 string directly to the Pico serial port."""
        if not self.is_connected:
            self.connect()
        assert self._ser is not None
        payload = data.encode("utf-8") if isinstance(data, str) else bytes(data)
        self._ser.write(payload)
        self._ser.flush()

    def read_all(self) -> str:
        """Read and decode any currently buffered serial output from the Pico."""
        if not self.is_connected:
            return ""
        assert self._ser is not None
        try:
            if hasattr(self._ser, "read_all"):
                raw = self._ser.read_all() or b""
            else:
                in_w = getattr(self._ser, "in_waiting", 0)
                raw = self._ser.read(in_w) if isinstance(in_w, int) and in_w > 0 else b""
            return raw.decode("utf-8", errors="replace").strip()
        except Exception as exc:
            logger.debug("[%s] read_all error: %s", self.name, exc)
            return ""

    def read_line(self, timeout: float = 0.5) -> str:
        """Read one newline-terminated line safely across Linux, macOS, and Windows."""
        if not self.is_connected:
            return ""
        assert self._ser is not None

        in_w = getattr(self._ser, "in_waiting", None)
        if isinstance(in_w, int):
            deadline = time.monotonic() + max(0.0, float(timeout))
            buf = bytearray()
            while time.monotonic() <= deadline:
                try:
                    waiting = getattr(self._ser, "in_waiting", 0)
                    if isinstance(waiting, int) and waiting > 0:
                        chunk = self._ser.read(waiting)
                        if chunk:
                            buf.extend(chunk)
                            if b"\n" in buf:
                                line = bytes(buf).splitlines()[0]
                                return line.decode("utf-8", errors="replace").strip()
                except Exception as exc:
                    logger.debug("[%s] read_line serial error: %s", self.name, exc)
                    return ""
                time.sleep(0.005)
            return bytes(buf).decode("utf-8", errors="replace").strip()

        try:
            raw = self._ser.readline()
            return (raw or b"").decode("utf-8", errors="replace").strip()
        except Exception as exc:
            logger.debug("[%s] read_line fallback error: %s", self.name, exc)
            return ""

    def send_key(self, key: str, delay_after: Optional[float] = None) -> float:
        """Send a single remote key tap and return the Unix timestamp of dispatch."""
        cmd = self.resolve_key_command(key)
        press_time = time.time()
        self.send_raw(f"{cmd}\n".encode("utf-8"))
        delay = self.default_delay_after if delay_after is None else float(delay_after)
        if delay > 0:
            time.sleep(delay)
        return press_time

    def send_keys(
        self,
        keys: Iterable[str],
        delay_between: Optional[float] = None,
    ) -> List[float]:
        """Send a sequence of keys with ``delay_between`` seconds between presses."""
        gap = self.default_delay_between if delay_between is None else float(delay_between)
        key_list = list(keys)
        timestamps: List[float] = []
        for idx, key in enumerate(key_list):
            is_last = idx == len(key_list) - 1
            ts = self.send_key(key, delay_after=0.0 if is_last else gap)
            timestamps.append(ts)
        return timestamps

    def hold_key(
        self,
        key: str,
        hold_ms: int = 1000,
        delay_after: Optional[float] = None,
    ) -> float:
        """Press and hold ``key`` for ``hold_ms`` milliseconds via ``H <key> <ms>``."""
        cmd = self.resolve_key_command(key)
        if cmd == "!":
            raise ValueError("Cannot hold the 'reboot' command.")
        clamped_ms = max(MIN_HOLD_MS, min(MAX_HOLD_MS, int(hold_ms)))
        press_time = time.time()
        self.send_raw(f"H {cmd} {clamped_ms}\n".encode("utf-8"))
        delay = self.default_delay_after if delay_after is None else float(delay_after)
        if delay > 0:
            time.sleep(delay)
        return press_time

    def key_down(self, key: str) -> float:
        """Press and hold ``key`` indefinitely via ``kd <key>`` until ``release_all()``."""
        cmd = self.resolve_key_command(key)
        if cmd == "!":
            raise ValueError("Cannot hold down the 'reboot' command.")
        press_time = time.time()
        self.send_raw(f"kd {cmd}\n".encode("utf-8"))
        return press_time

    def release_all(self) -> float:
        """Release all held keyboard and consumer keys via ``ku``."""
        ts = time.time()
        self.send_raw(b"ku\n")
        return ts

    key_up = release_all

    def wake_advertising(self, clear_buffer: bool = True, wait_sec: float = 0.15) -> str:
        """Re-trigger BLE advertising when disconnected (safe no-op if already connected)."""
        if not self.is_connected:
            self.connect()
        if clear_buffer:
            _ = self.read_all()
        self.send_raw(b"wake\n")
        if wait_sec > 0:
            time.sleep(wait_sec)
        return self.read_all()

    def soft_reboot(self) -> None:
        """Trigger a soft reboot (``rp2040.reboot()``) on the Pico and close serial."""
        self.send_raw(b"!\n")
        self.disconnect()

    def health_check(self) -> bool:
        """Verify the configured/detected Pico serial port exists and opens cleanly."""
        target = self.port or find_pico_serial_port(unique_id=self.unique_id)
        if not target or not _port_exists(target):
            return False
        was_open = self.is_connected
        try:
            if not was_open:
                self.connect()
            _ = self.read_all()
            return self.is_connected
        except Exception as exc:
            logger.debug("[%s] health_check failed: %s", self.name, exc)
            return False
        finally:
            if not was_open:
                self.disconnect()

    # ---- High-level convenience helpers ----

    def up(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("up", delay_after=delay_after)

    def down(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("down", delay_after=delay_after)

    def left(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("left", delay_after=delay_after)

    def right(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("right", delay_after=delay_after)

    def select(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("select", delay_after=delay_after)

    ok = select

    def back(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("back", delay_after=delay_after)

    def home(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("home", delay_after=delay_after)

    def volume_up(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("volume_up", delay_after=delay_after)

    def volume_down(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("volume_down", delay_after=delay_after)

    def mute(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("mute", delay_after=delay_after)

    def play_pause(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("play_pause", delay_after=delay_after)

    def power(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("power", delay_after=delay_after)


class MacFilterMixin:
    """EEPROM MAC filter commands supported by Android TV and Fire TV (Fire OS) firmwares."""

    def set_allowed_mac(self, mac: str, wait_sec: float = 0.2) -> str:
        """Persist an allowed target device MAC address to EEPROM via ``A<12 hex>``."""
        hex_mac = normalize_mac(mac)
        if not self.is_connected:  # type: ignore[attr-defined]
            self.connect()  # type: ignore[attr-defined]
        _ = self.read_all()  # type: ignore[attr-defined]
        self.send_raw(f"A{hex_mac}\n")  # type: ignore[attr-defined]
        return self.read_line(timeout=wait_sec)  # type: ignore[attr-defined]

    def clear_allowed_mac(self, wait_sec: float = 0.2) -> str:
        """Clear the allowed MAC filter from EEPROM via ``C``."""
        if not self.is_connected:  # type: ignore[attr-defined]
            self.connect()  # type: ignore[attr-defined]
        _ = self.read_all()  # type: ignore[attr-defined]
        self.send_raw("C\n")  # type: ignore[attr-defined]
        return self.read_line(timeout=wait_sec)  # type: ignore[attr-defined]

    def get_allowed_mac(self, wait_sec: float = 0.2) -> str:
        """Query the currently configured allowed MAC from EEPROM via ``L``."""
        if not self.is_connected:  # type: ignore[attr-defined]
            self.connect()  # type: ignore[attr-defined]
        _ = self.read_all()  # type: ignore[attr-defined]
        self.send_raw("L\n")  # type: ignore[attr-defined]
        return self.read_line(timeout=wait_sec)  # type: ignore[attr-defined]

    def get_bonded_mac(self, wait_sec: float = 0.2) -> str:
        """Query the bonded peer MAC address via ``B``."""
        if not self.is_connected:  # type: ignore[attr-defined]
            self.connect()  # type: ignore[attr-defined]
        _ = self.read_all()  # type: ignore[attr-defined]
        self.send_raw("B\n")  # type: ignore[attr-defined]
        return self.read_line(timeout=wait_sec)  # type: ignore[attr-defined]


class ManhattanAeroRemote(BasePicoRemote):
    """BLE HID remote for Manhattan Aero (TiVo OS) running ``manhattan_aero/ManhattanAeroRemote_pico_*.uf2``."""

    DEFAULT_BLE_NAME: str = "TiVo RCU"
    SKETCH_PATH: str = "manhattan_aero"

    TIVO_EXTRA_COMMANDS: Dict[str, str] = {
        "tivo": "h",
        "t": "h",
        "guide": "g",
        "epg": "g",
        "tv_guide": "g",
        "menu": "n",
        "options": "n",
        "info": "i",
        "fast_forward": ">",
        "ff": ">",
        "rewind": "<",
        "rw": "<",
    }

    DIRECT_CHARS: Tuple[str, ...] = BasePicoRemote.DIRECT_CHARS + (
        "t", "g", "n", "i", ">", "<",
    )

    def __init__(self, **kwargs):
        kwargs.setdefault("name", "ManhattanAeroRemote")
        super().__init__(**kwargs)

    @property
    def command_map(self) -> Dict[str, str]:
        merged = dict(self.BASE_COMMAND_MAP)
        merged.update(self.TIVO_EXTRA_COMMANDS)
        return merged

    def tivo(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("tivo", delay_after=delay_after)

    def guide(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("guide", delay_after=delay_after)

    def menu(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("menu", delay_after=delay_after)

    def info(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("info", delay_after=delay_after)

    def fast_forward(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("fast_forward", delay_after=delay_after)

    def rewind(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("rewind", delay_after=delay_after)


class AndroidTvRemote(MacFilterMixin, BasePicoRemote):
    """Generic Android TV BLE HID remote running ``android_tv/AndroidRemote_pico_*.uf2``."""

    DEFAULT_BLE_NAME: str = "Android TV Remote"
    SKETCH_PATH: str = "android_tv"

    ANDROID_EXTRA_COMMANDS: Dict[str, str] = {
        "enter": "e",
        "return": "e",
        "k": "o",
    }

    DIRECT_CHARS: Tuple[str, ...] = BasePicoRemote.DIRECT_CHARS + ("e", "k")

    def __init__(self, **kwargs):
        kwargs.setdefault("name", "AndroidTvRemote")
        super().__init__(**kwargs)

    @property
    def command_map(self) -> Dict[str, str]:
        merged = dict(self.BASE_COMMAND_MAP)
        merged.update(self.ANDROID_EXTRA_COMMANDS)
        return merged

    def enter(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("enter", delay_after=delay_after)


class FireTvRemote(MacFilterMixin, BasePicoRemote):
    """
    BLE HID remote for Amazon Fire TV devices running older Android-based Fire OS
    (``fire_tv/FireRemote_pico_*.uf2``). Not intended for Amazon's newer Linux-based Vega OS.
    """

    DEFAULT_BLE_NAME: str = "Fire TV Remote"
    SKETCH_PATH: str = "fire_tv"

    FIRETV_EXTRA_COMMANDS: Dict[str, str] = {
        "enter": "e",
        "return": "e",
        "menu": "n",
        "options": "n",
        "fast_forward": ">",
        "ff": ">",
        "f": ">",
        "rewind": "<",
        "rw": "<",
        "j": "<",
        "k": "o",
    }

    DIRECT_CHARS: Tuple[str, ...] = BasePicoRemote.DIRECT_CHARS + (
        "e", "n", ">", "<", "f", "j", "k",
    )

    def __init__(self, **kwargs):
        kwargs.setdefault("name", "FireTvRemote")
        super().__init__(**kwargs)

    @property
    def command_map(self) -> Dict[str, str]:
        merged = dict(self.BASE_COMMAND_MAP)
        merged.update(self.FIRETV_EXTRA_COMMANDS)
        return merged

    def enter(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("enter", delay_after=delay_after)

    def menu(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("menu", delay_after=delay_after)

    def fast_forward(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("fast_forward", delay_after=delay_after)

    def rewind(self, delay_after: Optional[float] = None) -> float:
        return self.send_key("rewind", delay_after=delay_after)


# Convenience aliases
ManhattanTivoRemote = ManhattanAeroRemote
TivoRemote = ManhattanAeroRemote
AndroidRemote = AndroidTvRemote
FireRemote = FireTvRemote


# ---------------------------------------------------------------------------
# Cross-platform interactive raw-terminal loop (macOS, Linux, Windows)
# ---------------------------------------------------------------------------

# Windows msvcrt extended arrow scan codes -> ANSI escape sequences used in key maps
_WIN_EXTENDED_KEYS: Dict[bytes, bytes] = {
    b"H": b"\x1b[A",  # Up Arrow
    b"P": b"\x1b[B",  # Down Arrow
    b"K": b"\x1b[D",  # Left Arrow
    b"M": b"\x1b[C",  # Right Arrow
}


def _safe_select(rlist, timeout: float = 0.05):
    try:
        readable, _, _ = select.select(rlist, [], [], timeout)
        return readable
    except (TypeError, ValueError, OSError):
        return rlist


def _poll_windows_key() -> Optional[bytes]:
    """Read one keystroke (normalized to POSIX bytes) from Windows console via msvcrt."""
    import msvcrt

    if not msvcrt.kbhit():
        return None
    ch = msvcrt.getch()
    if ch in (b"\x00", b"\xe0"):
        ext = msvcrt.getch()
        return _WIN_EXTENDED_KEYS.get(ext, ch + ext)
    if ch == b"\x08":  # Windows Backspace -> POSIX DEL
        return b"\x7f"
    return ch


def run_interactive_session(
    remote: BasePicoRemote,
    title: str,
    key_map: Dict[bytes, str],
    key_labels: Dict[str, str],
    print_controls_fn: Callable[[], None],
    connected_msg: str = "Target device bonded and ready.",
    disconnected_msg: str = "Re-advertising over BLE...",
    exit_msg: str = "Exiting remote CLI.",
    debug: bool = False,
) -> int:
    """Run an interactive terminal session on macOS, Linux, or Windows."""
    try:
        remote.connect()
    except Exception as exc:
        print(f"[ERROR] Failed to open serial port '{remote.port}': {exc}")
        return 1

    ser = remote._ser
    assert ser is not None

    print("=" * 64)
    print(f"   {title}")
    print(f"   Port: {remote.port} @ {remote.baud} baud | BLE Name: {remote.ble_name}")
    if debug:
        print("   [DEBUG MODE: streaming live Pico serial responses & latency]")
    print("=" * 64)
    print_controls_fn()

    is_ble_connected: Optional[bool] = None
    last_cmd_time: Optional[float] = None

    def _process_serial() -> None:
        nonlocal is_ble_connected, last_cmd_time
        in_w = getattr(ser, "in_waiting", 0)
        if not (isinstance(in_w, int) and in_w > 0):
            return
        try:
            raw_bytes = ser.read(in_w)
            if not raw_bytes:
                return
            for line in raw_bytes.decode("utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                if "CONNECTED & BONDED" in line or "BONDED TO" in line:
                    is_ble_connected = True
                    sys.stdout.write(f"\r  \033[92m● [BLE CONNECTED] {connected_msg}\033[0m\r\n")
                    sys.stdout.flush()
                elif line.startswith("[PICO-W] Key:"):
                    is_ble_connected = True
                elif "Disconnected from" in line or "Disconnected!" in line:
                    is_ble_connected = False
                    sys.stdout.write(f"\r  \033[93m○ [BLE DISCONNECTED] {disconnected_msg}\033[0m\r\n")
                    sys.stdout.flush()

                if debug:
                    latency_str = ""
                    if last_cmd_time is not None and ("Key:" in line or "reboot" in line.lower()):
                        latency_ms = (time.perf_counter() - last_cmd_time) * 1000.0
                        latency_str = f" ({latency_ms:.1f} ms)"
                        last_cmd_time = None
                    sys.stdout.write(f"\r  \033[90m< {line}{latency_str}\033[0m\r\n")
                    sys.stdout.flush()
        except Exception as exc:
            if debug:
                sys.stdout.write(f"\r  \033[91m[SERIAL READ ERROR] {exc}\033[0m\r\n")
                sys.stdout.flush()

    def _handle_input(raw_input: bytes) -> bool:
        """Process one keystroke; return False to exit the loop."""
        nonlocal last_cmd_time
        if not raw_input:
            return True
        if raw_input == b"\x03":  # Ctrl-C
            sys.stdout.write(f"\r\n{exit_msg}\r\n")
            sys.stdout.flush()
            return False
        if raw_input == b"?":
            print_controls_fn()
            return True

        cmd = key_map.get(raw_input)
        if cmd:
            last_cmd_time = time.perf_counter()
            remote.send_raw(f"{cmd}\n")
            label = key_labels.get(cmd, cmd)
            hint = (
                " \033[93m(BLE disconnected — waking advertising)\033[0m"
                if is_ble_connected is False
                else ""
            )
            sys.stdout.write(f"\r  Sent -> {label}{hint}\r\n")
            sys.stdout.flush()
        elif debug:
            sys.stdout.write(f"\r  \033[90m[DEBUG] Unmapped input: {raw_input!r}\033[0m\r\n")
            sys.stdout.flush()
        return True

    if sys.platform == "win32":
        try:
            while True:
                _process_serial()
                raw_input = _poll_windows_key()
                if raw_input is not None:
                    if not _handle_input(raw_input):
                        break
                else:
                    time.sleep(0.02)
        except KeyboardInterrupt:
            sys.stdout.write(f"\r\n{exit_msg}\r\n")
            sys.stdout.flush()
        finally:
            remote.disconnect()
        return 0

    import termios
    import tty

    fd = sys.stdin.fileno()
    old_settings = termios.tcgetattr(fd)
    watch_list = [sys.stdin]
    try:
        if hasattr(ser, "fileno") and isinstance(ser.fileno(), int):
            watch_list.append(ser)
    except Exception:
        pass

    try:
        tty.setraw(fd)
        while True:
            rlist = _safe_select(watch_list, timeout=0.05)
            _process_serial()
            if sys.stdin in rlist:
                raw_input = os.read(fd, 32)
                if not _handle_input(raw_input):
                    break
    finally:
        termios.tcsetattr(fd, termios.TCSADRAIN, old_settings)
        remote.disconnect()

    return 0
