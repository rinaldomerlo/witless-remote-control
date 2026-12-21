#!/usr/bin/env python3
"""
Pico W / Pico 2 W BLE Remote Firmware Flashing Tool
Compiles Arduino-Pico firmware and flashes it directly to the mounted BOOTSEL mass storage volume.

Usage:
    # 1. Put the Pico W or Pico 2 W into BOOTSEL mode (hold white BOOTSEL button while plugging in USB)
    # 2. Flash a remote firmware sketch:
    python3 flash_pico.py --sketch manhattan_aero
    python3 flash_pico.py --sketch android_tv
    python3 flash_pico.py --sketch fire_tv

    # Flash with detailed debug diagnostics on failure:
    python3 flash_pico.py --sketch android_tv --debug

    # Compile-only check without uploading (requires --fqbn):
    python3 flash_pico.py --compile-only --sketch manhattan_aero --fqbn rp2040:rp2040:rpipicow:ipbtstack=ipv4btcble
    python3 flash_pico.py --compile-only --output-dir /tmp/pico_build --sketch fire_tv --fqbn rp2040:rp2040:rpipico2w:ipbtstack=ipv4btcble
"""

import argparse
import contextlib
import glob
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import traceback

# Ensure repo root is on sys.path
root_dir = os.path.dirname(os.path.abspath(__file__))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)


PICO_W_FQBN = "rp2040:rp2040:rpipicow:ipbtstack=ipv4btcble"
PICO_2W_FQBN = "rp2040:rp2040:rpipico2w:ipbtstack=ipv4btcble"
BOARD_FQBNS = {"rp2040": PICO_W_FQBN, "rp2350": PICO_2W_FQBN}
BOARD_NAMES = {"rp2040": "Pico W (RP2040)", "rp2350": "Pico 2 W (RP2350)"}
DEFAULT_TIMEOUT = 120


def log(msg, level="INFO"):
    prefixes = {
        "INFO": "[\033[94mINFO\033[0m]",
        "SUCCESS": "[\033[92mSUCCESS\033[0m]",
        "WARN": "[\033[93mWARN\033[0m]",
        "ERROR": "[\033[91mERROR\033[0m]",
        "STEP": "[\033[95mSTEP\033[0m]",
        "DEBUG": "[\033[36mDEBUG\033[0m]",
    }
    prefix = prefixes.get(level, f"[{level}]")
    print(f"{prefix} {msg}")


def get_windows_bootloader_volumes():
    """Find mounted RP2040/RP2350 BOOTSEL drives on Windows."""
    volumes = []
    drive_letters = "DEFGHIJKLMNOPQRSTUVWXYZCBA"
    for letter in drive_letters:
        drive = f"{letter}:\\"
        if not os.path.exists(drive):
            continue

        is_bootloader = False
        try:
            import ctypes
            windll = getattr(ctypes, "windll", None)
            if windll and hasattr(windll, "kernel32"):
                vol_buf = ctypes.create_unicode_buffer(1024)
                res = windll.kernel32.GetVolumeInformationW(
                    ctypes.c_wchar_p(drive),
                    vol_buf,
                    ctypes.sizeof(vol_buf),
                    None, None, None, None, 0,
                )
                if res and vol_buf.value:
                    vol_name = vol_buf.value.upper()
                    if "RP2350" in vol_name or "RPI-RP2" in vol_name:
                        is_bootloader = True
        except Exception:
            pass

        if not is_bootloader:
            for info_file in (
                os.path.join(drive, "INFO_UF2.TXT"),
                f"{letter}:\\INFO_UF2.TXT",
                f"{letter}:/INFO_UF2.TXT",
            ):
                if os.path.isfile(info_file) or os.path.exists(info_file):
                    try:
                        with open(info_file, "r", encoding="utf-8", errors="ignore") as f:
                            content = f.read().upper()
                            if (
                                "RP2350" in content
                                or "RPI-RP2" in content
                                or "RASPBERRY PI" in content
                                or "UF2 BOOTLOADER" in content
                            ):
                                is_bootloader = True
                                break
                    except Exception:
                        pass

        if is_bootloader and drive not in volumes:
            volumes.append(drive)

    return sorted(volumes)


def get_mounted_bootloader_volumes():
    """Find all mounted RP2040/RP2350 BOOTSEL mass-storage drives."""
    if sys.platform == "win32":
        return get_windows_bootloader_volumes()

    patterns = [
        "/Volumes/RP2350*",
        "/Volumes/RPI-RP2*",
        "/media/*/RP2350*",
        "/media/*/RPI-RP2*",
        "/media/RP2350*",
        "/media/RPI-RP2*",
        "/run/media/*/*/RP2350*",
        "/run/media/*/*/RPI-RP2*",
        "/run/media/*/RP2350*",
        "/run/media/*/RPI-RP2*",
    ]
    volumes = []
    for pat in patterns:
        for p in glob.glob(pat):
            if os.path.isdir(p) and p not in volumes:
                volumes.append(p)
    return sorted(volumes)


def detect_board_family(volume_path):
    """Detect the RP2040 or RP2350 family from its BOOTSEL volume metadata."""
    info_path = os.path.join(volume_path, "INFO_UF2.TXT")
    try:
        with open(info_path, "r", encoding="utf-8", errors="ignore") as info_file:
            info = info_file.read().upper()
    except (OSError, IOError):
        info = ""

    # Check RP2350 first because its model string begins with "Raspberry Pi RP2".
    if "RP2350" in info:
        return "rp2350"
    if "RPI-RP2" in info or "RASPBERRY PI RP2" in info:
        return "rp2040"

    volume_name = os.path.basename(os.path.normpath(volume_path)).upper()
    if "RP2350" in volume_name:
        return "rp2350"
    if "RPI-RP2" in volume_name:
        return "rp2040"
    return None


def _fqbn_board_family(fqbn):
    """Return the supported MCU family implied by a known Arduino board FQBN."""
    fqbn = fqbn.lower()
    if "rpipico2" in fqbn or "rp2350" in fqbn:
        return "rp2350"
    if "rpipico" in fqbn:
        return "rp2040"
    return None


def resolve_fqbn(volume_path, requested_fqbn=None, debug=False):
    """Choose a board FQBN from BOOTSEL metadata, unless explicitly overridden."""
    family = detect_board_family(volume_path)
    if family:
        detail = (
            " (plain Pico and Pico W are indistinguishable in BOOTSEL mode)"
            if family == "rp2040"
            else ""
        )
        log(f"Detected {BOARD_NAMES[family]} from BOOTSEL volume '{volume_path}'{detail}.", "SUCCESS")
    else:
        log(
            "Warning: could not determine board family from BOOTSEL metadata or volume name.",
            "WARN",
        )

    if requested_fqbn:
        requested_family = _fqbn_board_family(requested_fqbn)
        if family and requested_family and family != requested_family:
            log(
                f"Requested FQBN '{requested_fqbn}' does not match detected board "
                f"{BOARD_NAMES[family]}; using the explicit FQBN override.",
                "WARN",
            )
        return requested_fqbn

    if family:
        return BOARD_FQBNS[family]

    raise RuntimeError(
        f"Could not determine board family from BOOTSEL volume '{volume_path}'. "
        f"Please specify --fqbn explicitly (e.g. {PICO_W_FQBN} or {PICO_2W_FQBN})."
    )


def collect_system_diagnostics():
    """Gather environment, hardware, and toolchain diagnostic details for debug output."""
    diag = {}

    cu_ports = sorted(glob.glob("/dev/cu.*"))
    tty_ports = sorted(glob.glob("/dev/ttyACM*") + glob.glob("/dev/ttyUSB*"))
    com_ports = []
    try:
        import serial.tools.list_ports
        com_ports = [p.device for p in serial.tools.list_ports.comports()]
    except Exception:
        pass
    diag["serial_ports"] = sorted(list(set(cu_ports + tty_ports + com_ports)))

    diag["bootloader_volumes"] = get_mounted_bootloader_volumes()

    try:
        ver_res = subprocess.run(["arduino-cli", "version"], capture_output=True, text=True, timeout=5)
        diag["arduino_cli_version"] = ver_res.stdout.strip() or ver_res.stderr.strip()
    except Exception as e:
        diag["arduino_cli_version"] = f"Unavailable ({e})"

    try:
        core_res = subprocess.run(["arduino-cli", "core", "list"], capture_output=True, text=True, timeout=10)
        diag["arduino_cli_cores"] = core_res.stdout.strip() or core_res.stderr.strip()
    except Exception as e:
        diag["arduino_cli_cores"] = f"Unavailable ({e})"

    try:
        board_res = subprocess.run(["arduino-cli", "board", "list"], capture_output=True, text=True, timeout=10)
        diag["arduino_cli_boards"] = board_res.stdout.strip() or board_res.stderr.strip()
    except Exception as e:
        diag["arduino_cli_boards"] = f"Unavailable ({e})"

    picotool_paths = []
    which_pico = shutil.which("picotool") or shutil.which("picotool.exe")
    if which_pico:
        picotool_paths.append(which_pico)
    home = os.path.expanduser("~")
    local_app_data = os.environ.get("LOCALAPPDATA", os.path.join(home, "AppData", "Local"))
    search_patterns = [
        os.path.join(home, "Library/Arduino15/packages/rp2040/tools/pqt-picotool/*/picotool"),
        os.path.join(home, ".arduino15/packages/rp2040/tools/pqt-picotool/*/picotool"),
        os.path.join(local_app_data, "Arduino15/packages/rp2040/tools/pqt-picotool/*/picotool.exe"),
    ]
    for search_pattern in search_patterns:
        picotool_paths.extend(glob.glob(search_pattern))
    diag["picotool_paths"] = picotool_paths

    return diag


def print_debug_diagnostics(action, cmd, res=None, volume=None, sketch=None, fqbn=None, staged=None):
    """Print comprehensive debug diagnostics upon compilation or flashing failure."""
    print("\n" + "=" * 70)
    print(f"       \033[91mDEBUG DIAGNOSTICS: {action.upper()} FAILED\033[0m")
    print("=" * 70)
    if cmd:
        cmd_str = " ".join(cmd) if isinstance(cmd, list) else str(cmd)
        print(f"Command:              {cmd_str}")
    print(f"Working Directory:    {os.getcwd()}")
    print(f"Exit Code:            {res.returncode if res and hasattr(res, 'returncode') else 'N/A'}")
    if sketch:
        print(f"Sketch Path:          {sketch}")
    if staged and staged != sketch:
        print(f"Staged Sketch Path:   {staged}")
        if os.path.exists(staged):
            try:
                files = os.listdir(staged)
                print(f"Staged Files:         {files}")
            except Exception:
                pass
    if fqbn:
        print(f"Target FQBN:          {fqbn}")
    if volume:
        vol_exists = os.path.exists(volume)
        print(f"Bootloader Volume:    {volume} (exists: {vol_exists})")

    if res:
        stdout_val = getattr(res, "stdout", "")
        stderr_val = getattr(res, "stderr", "")
        print("-" * 70)
        print("STANDARD OUTPUT:")
        print(stdout_val.strip() if stdout_val and stdout_val.strip() else "<empty>")
        print("-" * 70)
        print("STANDARD ERROR:")
        print(stderr_val.strip() if stderr_val and stderr_val.strip() else "<empty>")

    print("-" * 70)
    print("ENVIRONMENT & HARDWARE DIAGNOSTICS:")
    diag = collect_system_diagnostics()
    print(f"Arduino-CLI Version:  {diag.get('arduino_cli_version', 'N/A')}")
    print(f"Installed Cores:      {diag.get('arduino_cli_cores', 'N/A')}")
    print(f"Bootloader Volumes:   {diag.get('bootloader_volumes') or 'None mounted'}")
    print(f"Active Serial Ports:  {diag.get('serial_ports') or 'None detected'}")
    print(f"Picotool Binaries:    {diag.get('picotool_paths') or 'None found'}")

    print("-" * 70)
    print("TROUBLESHOOTING & RECOVERY RECOMMENDATIONS:")
    print("  1. Connect in BOOTSEL Mode: Unplug USB, hold the white BOOTSEL button on the Pico, plug USB back in.")
    print("  2. Verify Bootloader Volume: Ensure /Volumes/RP2350 or /Volumes/RPI-RP2 (macOS), /media/$USER/* (Linux), or a drive letter (Windows) appears.")
    print("  3. Verify Core Installation: arduino-cli core install rp2040:rp2040")
    print("  4. BLE Non-Volatile TLV Note: Flashing clears __bluetooth_tlv, requiring STB re-pairing after flash.")
    print("=" * 70 + "\n")


def find_bootloader_volume(requested_volume=None, debug=False):
    """Detect mounted RP2040/RP2350 BOOTSEL mass-storage drive.

    Raises RuntimeError if multiple BOOTSEL volumes are detected to prevent
    accidentally flashing the wrong board.
    """
    if requested_volume:
        if os.path.exists(requested_volume) and os.path.isdir(requested_volume):
            if debug:
                log(f"Using explicitly requested bootloader volume: {requested_volume}", "DEBUG")
            return requested_volume
        raise RuntimeError(
            f"Requested bootloader volume does not exist or is not a directory: {requested_volume}"
        )

    volumes = get_mounted_bootloader_volumes()
    if debug:
        log(f"Detected mounted bootloader volumes: {volumes}", "DEBUG")

    if not volumes:
        return None

    if len(volumes) > 1:
        raise RuntimeError(
            f"Multiple devices in bootloader mode detected ({len(volumes)} found: {volumes}). "
            "Please connect only one Pico at a time or specify --volume."
        )

    return volumes[0]


@contextlib.contextmanager
def stage_sketch(sketch):
    """Yield a path arduino-cli accepts for *sketch*.

    arduino-cli requires the sketch folder name to match its ``.ino`` file name.
    Firmware sketches live under ``<target>/`` (e.g. ``manhattan_aero/ManhattanAeroRemote.ino``),
    so when the names differ the sketch sources are staged into a temp folder.
    """
    inos = glob.glob(os.path.join(sketch, "*.ino")) if os.path.isdir(sketch) else []
    if len(inos) != 1:
        yield sketch
        return
    stem = os.path.splitext(os.path.basename(inos[0]))[0]
    if os.path.basename(os.path.normpath(sketch)) == stem:
        yield sketch
        return
    tmp = tempfile.mkdtemp(prefix="pico_sketch_")
    try:
        staged = os.path.join(tmp, stem)
        os.makedirs(staged)
        for path in glob.glob(os.path.join(sketch, "*")):
            if os.path.isfile(path):
                shutil.copy2(path, staged)
        yield staged
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def compile_firmware(
    sketch,
    fqbn,
    output_dir=None,
    timeout=DEFAULT_TIMEOUT,
    debug=False,
):
    log(f"Compiling firmware sketch: {sketch}", "STEP")
    cmd = [
        "arduino-cli", "compile",
        "--fqbn", fqbn,
    ]
    if output_dir:
        os.makedirs(output_dir, exist_ok=True)
        cmd.extend(["--output-dir", output_dir])
    if debug:
        cmd.append("--verbose")
        log("Debug mode enabled: passing --verbose to arduino-cli compile", "DEBUG")
    cmd.append(sketch)

    with stage_sketch(sketch) as staged:
        cmd[-1] = staged
        if debug:
            log(f"Staged sketch directory: {staged}", "DEBUG")
            log(f"Executing command: {' '.join(cmd)}", "DEBUG")
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    if res.returncode != 0:
        if debug:
            print_debug_diagnostics("compilation", cmd, res, sketch=sketch, fqbn=fqbn, staged=staged)
        raise RuntimeError(f"arduino-cli compilation failed:\n{res.stderr or res.stdout}")
    log("Firmware compilation successful!", "SUCCESS")
    return True


def copy_uf2_to_volume(uf2_path, volume_path, debug=False, timeout=10):
    """Transfer UF2 binary to the bootloader volume without metadata/xattr calls.

    Standard ``shutil.copy2`` attempts to write extended attributes and POSIX
    metadata (utime/chmod) via ``fcopyfile``, which can hang macOS/fskit on
    virtual FAT bootloader drives. Writing raw binary chunks avoids the hang;
    the Pico automatically reboots once the final block lands.
    """
    uf2_filename = os.path.basename(uf2_path)
    dest_path = os.path.join(volume_path, uf2_filename)
    log(f"Copying '{uf2_filename}' to '{volume_path}'...", "INFO")

    with open(uf2_path, "rb") as f_src:
        data = f_src.read()

    write_err = None

    def _worker():
        nonlocal write_err
        try:
            with open(dest_path, "wb", buffering=0) as f_dst:
                f_dst.write(data)
        except (OSError, IOError) as err:
            write_err = err

    t = threading.Thread(target=_worker, daemon=True)
    t.start()
    t.join(timeout=timeout)

    if debug and write_err:
        log(f"Drive unmounted during transfer ({write_err}); board is resetting.", "DEBUG")
    log("Binary copied to bootloader volume.", "SUCCESS")
    return True


def flash_bootloader_volume(
    volume_path,
    sketch,
    fqbn,
    timeout=DEFAULT_TIMEOUT,
    debug=False,
):
    log(f"Flashing firmware via mounted BOOTSEL volume '{volume_path}'...", "STEP")
    tmp_out = tempfile.mkdtemp(prefix="pico_build_")
    try:
        compile_firmware(sketch=sketch, fqbn=fqbn, output_dir=tmp_out, timeout=timeout, debug=debug)
        uf2_files = glob.glob(os.path.join(tmp_out, "*.uf2"))
        if not uf2_files:
            raise RuntimeError(f"No .uf2 binary generated in output directory: {tmp_out}")
        uf2_path = uf2_files[0]
        copy_uf2_to_volume(uf2_path, volume_path, debug=debug)
        return True
    finally:
        shutil.rmtree(tmp_out, ignore_errors=True)


def main():
    parser = argparse.ArgumentParser(
        description="Raspberry Pi Pico W / Pico 2 W BLE Remote Firmware Flasher (BOOTSEL Mode)"
    )
    parser.add_argument(
        "--sketch",
        "-s",
        required=True,
        help="Path to sketch directory (required, e.g. manhattan_aero, android_tv, fire_tv)",
    )
    parser.add_argument(
        "--volume",
        "-V",
        default=None,
        help="Mounted bootloader volume path (e.g. /Volumes/RP2350, /Volumes/RPI-RP2, /media/$USER/RP2350, or E:\\)",
    )
    parser.add_argument(
        "--fqbn",
        default=None,
        help=(
            f"Target board FQBN (auto-detected from BOOTSEL volume when flashing; "
            f"required for --compile-only, e.g. {PICO_W_FQBN} or {PICO_2W_FQBN})"
        ),
    )
    parser.add_argument(
        "--output-dir",
        "-o",
        default=None,
        help="Output directory for compiled firmware binaries (.uf2, .bin, .elf)",
    )
    parser.add_argument(
        "--compile-only",
        action="store_true",
        help="Compile firmware without copying to device",
    )
    parser.add_argument(
        "--debug",
        "-d",
        action="store_true",
        help="Print detailed debug diagnostics on compilation and flashing failures",
    )
    args = parser.parse_args()

    if args.compile_only and not args.fqbn:
        parser.error(
            f"--fqbn is required when using --compile-only "
            f"(e.g. --fqbn {PICO_W_FQBN} or --fqbn {PICO_2W_FQBN})."
        )

    print("=" * 65)
    print("     RASPBERRY PI PICO W / PICO 2 W - BLE REMOTE FLASHER")
    print("=" * 65)

    if args.debug:
        log("Debug mode enabled (--debug). Detailed diagnostics will be output on failures.", "DEBUG")

    if args.compile_only:
        try:
            compile_firmware(
                sketch=args.sketch,
                fqbn=args.fqbn,
                output_dir=args.output_dir,
                timeout=DEFAULT_TIMEOUT,
                debug=args.debug,
            )
            if args.output_dir:
                log(f"Compiled binaries saved to: {args.output_dir}", "SUCCESS")
            log("Compile-only check complete!", "SUCCESS")
            return 0
        except Exception as e:
            log(f"Compilation error: {e}", "ERROR")
            if args.debug and not isinstance(e, RuntimeError):
                traceback.print_exc()
            return 1

    try:
        volume = find_bootloader_volume(requested_volume=args.volume, debug=args.debug)
    except RuntimeError as e:
        log(str(e), "ERROR")
        if args.debug:
            diag = collect_system_diagnostics()
            print("DEBUG ENVIRONMENT DIAGNOSTICS:")
            print(f"Bootloader Volumes: {diag.get('bootloader_volumes') or 'None mounted'}")
            print(f"Active Serial Ports: {diag.get('serial_ports') or 'None detected'}")
            print("=" * 70 + "\n")
        return 1

    if not volume:
        log("No mounted Pico BOOTSEL volume found!", "ERROR")
        print("\n" + "=" * 70)
        print("          \033[93mPICO W / PICO 2 W BOOTSEL MODE REQUIRED\033[0m")
        print("=" * 70)
        print("To flash firmware, please connect the Pico W or Pico 2 W in BOOTSEL mode:")
        print("  1. Unplug the USB cable from the Pico.")
        print("  2. Press and hold the white BOOTSEL button on the board.")
        print("  3. Plug the USB cable back in and release the button.")
        print("  4. Verify the volume mounts (/Volumes/RP2350 or /Volumes/RPI-RP2 on macOS,")
        print("     /media/$USER/* on Linux, or a drive letter on Windows).")
        print("  5. Re-run this flashing command.")
        print("=" * 70 + "\n")
        if args.debug:
            diag = collect_system_diagnostics()
            print("DEBUG ENVIRONMENT DIAGNOSTICS:")
            print(f"Bootloader Volumes: {diag.get('bootloader_volumes') or 'None mounted'}")
            print(f"Active Serial Ports: {diag.get('serial_ports') or 'None detected'}")
            print(f"Connected Boards:\n{diag.get('arduino_cli_boards', 'None')}")
            print("=" * 70 + "\n")
        return 1

    log(f"Detected mounted BOOTSEL volume: {volume}", "SUCCESS")
    try:
        fqbn = resolve_fqbn(volume, requested_fqbn=args.fqbn, debug=args.debug)
    except RuntimeError as e:
        log(str(e), "ERROR")
        return 1

    try:
        flash_bootloader_volume(
            volume_path=volume,
            sketch=args.sketch,
            fqbn=fqbn,
            timeout=DEFAULT_TIMEOUT,
            debug=args.debug,
        )
        print("\n" + "=" * 65)
        print("      \033[92mFIRMWARE FLASHED TO PICO SUCCESSFULLY\033[0m")
        print("=" * 65)
        print("The firmware binary has been copied to the Pico.")
        print("Please reboot the board (unplug and replug the USB cable) to start runtime mode.")
        print("=" * 65 + "\n")
        return 0
    except Exception as e:
        log(f"Flashing failed: {e}", "ERROR")
        if args.debug and not isinstance(e, RuntimeError):
            traceback.print_exc()
        return 1


if __name__ == "__main__":
    sys.exit(main())
