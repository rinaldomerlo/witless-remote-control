# witless-remote-control

Pre-compiled standalone Bluetooth Low Energy (BLE) remote control firmwares (`.uf2`) and USB serial CLI tools for the **Raspberry Pi Pico W** and **Raspberry Pi Pico 2 W**.

No Arduino IDE or compiling required — just drag and drop the `.uf2` file for your board.

## Available Remotes

| Platform | Pico W Firmware (RP2040) | Pico 2 W Firmware (RP2350) | CLI Tool | Advertised BLE Name |
| --- | --- | --- | --- | --- |
| **Manhattan Aero (TiVo OS)** | [`manhattan_aero/ManhattanAeroRemote_pico_w.uf2`](manhattan_aero/ManhattanAeroRemote_pico_w.uf2) | [`manhattan_aero/ManhattanAeroRemote_pico_2w.uf2`](manhattan_aero/ManhattanAeroRemote_pico_2w.uf2) | [`manhattan_aero/manhattan_aero_remote_cli.py`](manhattan_aero/manhattan_aero_remote_cli.py) | `TiVo RCU` |
| **Generic Android TV** | [`android_tv/AndroidRemote_pico_w.uf2`](android_tv/AndroidRemote_pico_w.uf2) | [`android_tv/AndroidRemote_pico_2w.uf2`](android_tv/AndroidRemote_pico_2w.uf2) | [`android_tv/android_remote_cli.py`](android_tv/android_remote_cli.py) | `Android TV Remote` |
| **Amazon Fire TV (Fire OS only)** | [`fire_tv/FireRemote_pico_w.uf2`](fire_tv/FireRemote_pico_w.uf2) | [`fire_tv/FireRemote_pico_2w.uf2`](fire_tv/FireRemote_pico_2w.uf2) | [`fire_tv/fire_tv_remote_cli.py`](fire_tv/fire_tv_remote_cli.py) | `Fire TV Remote` |

> **Fire TV OS compatibility:** The `fire_tv` firmware is built for older **Android-based Fire OS** devices (e.g., Fire TV Cube / older Fire TV Sticks). It is **not** intended for newer Fire TV devices running Amazon's proprietary Linux-based **Vega OS**.

---

## Prerequisites

- A [**Raspberry Pi Pico W**](https://www.raspberrypi.com/products/raspberry-pi-pico/) or [**Raspberry Pi Pico 2 W**](https://www.raspberrypi.com/products/raspberry-pi-pico-2/)
- A **data-capable USB cable** (micro-USB)
- *(For the Python CLI tools)* [**Python 3.9+**](https://www.python.org/downloads/) and `pyserial` (`pip install -r requirements.txt`)

---

## Flashing Instructions (macOS, Windows & Linux)

Make sure you pick the `.uf2` file that matches your board:
- **`*_pico_w.uf2`** → Raspberry Pi **Pico W** (mounts as `RPI-RP2`)
- **`*_pico_2w.uf2`** → Raspberry Pi **Pico 2 W** (mounts as `RP2350`)

1. **Enter BOOTSEL mode:**
   - Unplug the Pico from USB.
   - Press and hold the white **BOOTSEL** button on the board.
   - While holding **BOOTSEL**, plug the Pico into your computer, then release the button.
   - A removable USB drive will appear:
     - **Pico W:** `RPI-RP2`
     - **Pico 2 W:** `RP2350`

2. **Copy the `.uf2` file to the drive:**
   - **Finder (macOS) / File Explorer (Windows) / File Manager (Linux):**
     Drag and drop the matching `.uf2` file onto the `RPI-RP2` or `RP2350` drive.
   - **Or from a terminal:**
     - **macOS:**
       ```bash
       # Example — Android TV on Pico W:
       cp android_tv/AndroidRemote_pico_w.uf2 /Volumes/RPI-RP2/

       # Example — Android TV on Pico 2 W:
       cp android_tv/AndroidRemote_pico_2w.uf2 /Volumes/RP2350/
       ```
     - **Windows (PowerShell)** *(replace `E:` with the Pico's drive letter)*:
       ```powershell
       # Example — Android TV on Pico W:
       Copy-Item android_tv\AndroidRemote_pico_w.uf2 E:\

       # Example — Android TV on Pico 2 W:
       Copy-Item android_tv\AndroidRemote_pico_2w.uf2 E:\
       ```

3. **Done:**
   - The drive will eject automatically and the Pico will reboot into the remote firmware (its onboard LED will start blinking).
   - *(Note: macOS may show a harmless "Disk Not Ejected Properly" notification when the Pico reboots.)*

---

## Pairing & Usage

### LED Status (All Remotes)

| Onboard LED | Meaning |
| --- | --- |
| Blinking | Advertising over BLE, waiting to pair/connect |
| Solid ON | Connected to the target device |
| Brief blink OFF | Key command transmitted |

### Pairing

1. Power on the flashed Pico via USB (the onboard LED will blink).
2. On your target device, open Bluetooth remote/accessory pairing settings and pair with:
   - **`TiVo RCU`** (Manhattan Aero / TiVo OS)
   - **`Android TV Remote`** (Generic Android TV)
   - **`Fire TV Remote`** (Amazon Fire TV — Android-based Fire OS only)
3. Once paired, the LED turns **solid ON**.

---

## Python CLI Tools

Each remote includes a cross-platform (**macOS, Windows & Linux**) interactive and scripted CLI tool powered by [`pico_remote.py`](pico_remote.py).

### Install Python dependency

```bash
pip install -r requirements.txt
```

### Usage Examples

```bash
# Launch interactive keyboard remote (auto-detects connected Pico):
python3 manhattan_aero/manhattan_aero_remote_cli.py
python3 android_tv/android_remote_cli.py
python3 fire_tv/fire_tv_remote_cli.py

# Interactive mode with live Pico serial telemetry & response latency:
python3 android_tv/android_remote_cli.py --debug

# One-shot key tap, sequence, or timed hold:
python3 android_tv/android_remote_cli.py --key home
python3 fire_tv/fire_tv_remote_cli.py --keys home down right select --delay 0.6
python3 manhattan_aero/manhattan_aero_remote_cli.py --hold power 1500

# Utility commands (available on all CLIs):
python3 android_tv/android_remote_cli.py --list-keys
python3 android_tv/android_remote_cli.py --list-ports
python3 android_tv/android_remote_cli.py --health
python3 android_tv/android_remote_cli.py --wake
python3 android_tv/android_remote_cli.py --reboot

# EEPROM MAC filter management (android_remote_cli.py & fire_tv_remote_cli.py):
python3 android_tv/android_remote_cli.py --allow-mac AA:BB:CC:DD:EE:FF
python3 android_tv/android_remote_cli.py --list-mac
python3 android_tv/android_remote_cli.py --clear-mac
```

*(On Windows, use `python` or `py` if `python3` is not in your PATH, and pass `--port COM3` if multiple Picos are connected.)*

---

## Raw USB Serial Reference (`115200` baud)

You can also connect directly with any serial monitor (e.g., [PuTTY](https://www.putty.org/) on Windows, `screen`/`minicom` on macOS/Linux) at **115200 baud** and send newline-terminated commands:

| Command | Aliases | Action | Manhattan Aero | Android TV | Fire TV (Fire OS) |
| --- | --- | --- | :---: | :---: | :---: |
| `u` | `up` | Up | ✓ | ✓ | ✓ |
| `d` | `down` | Down | ✓ | ✓ | ✓ |
| `l` | `left` | Left | ✓ | ✓ | ✓ |
| `r` | `right` | Right | ✓ | ✓ | ✓ |
| `s` | `select`, `ok`, *(space)* | Select / OK (`DPAD_CENTER`) | ✓ | ✓ | ✓ |
| `e` | `enter` | Hardware Enter (`KEY_RETURN`) | — | ✓ | ✓ |
| `b` | `back` | Back | ✓ | ✓ | ✓ |
| `h` | `home` *(TiVo also: `t`, `tivo`)* | Home / TiVo Dashboard | ✓ | ✓ | ✓ |
| `g` | `guide` | EPG Guide | ✓ | — | — |
| `n` | `menu` | Menu | ✓ | — | ✓ |
| `i` | `info` | Info | ✓ | — | — |
| `+` | `=` *(TiVo/Fire: `volup`, `volume_up`; Android: `vol+`)* | Volume Up | ✓ | ✓ | ✓ |
| `-` | `_` *(TiVo/Fire: `voldown`, `volume_down`; Android: `vol-`)* | Volume Down | ✓ | ✓ | ✓ |
| `m` | `mute` | Mute | ✓ | ✓ | ✓ |
| `p` | `play`, `pause` *(TiVo/Fire also: `play_pause`)* | Play / Pause | ✓ | ✓ | ✓ |
| `>` | `ff`, `fast_forward` *(Fire also: `f`)* | Fast Forward | ✓ | — | ✓ |
| `<` | `rw`, `rewind` *(Fire also: `j`)* | Rewind | ✓ | — | ✓ |
| `o` | `power` *(Android/Fire also: `k`)* | Power / Wake | ✓ | ✓ | ✓ |

#### Hold, Release & Control Commands (All Remotes)

- `h <key> [ms]` — Hold `<key>` for `ms` milliseconds (default `50`, max `60000`), e.g. `h u 500`
- `kd <key>` — Press and hold `<key>` down until released
- `ku` — Release all held keys
- `!` or `reboot` — Soft reboot the Pico
- *(When disconnected)* Sending any command wakes/re-enables BLE advertising.

#### EEPROM MAC Filter Commands (Android TV & Fire TV)

- `A<12 hex chars>` — Save allowed device MAC to EEPROM (e.g., `AAABBCCDDEEFF`)
- `C` — Clear allowed MAC from EEPROM
- `L` — Show currently configured allowed MAC
- `B` — Show bonded device MAC
