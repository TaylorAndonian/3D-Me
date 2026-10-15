# FootScanner / 3D-Me — Project Notes
*Last updated: 2026-10-14*
*Upload this file at the start of any new chat session so the AI can get up to speed instantly.*


## 2026-10-14 update — v2 software stack (read this first)

All three pieces now exist and share one protocol (`PROTOCOL.md` in the project root):

| Piece | Where | Status |
|---|---|---|
| Arm firmware v2.0.0 | `Firmware/src/FootScanner/` (+ `Firmware/releases/v2.0.0/`) | Rewritten. Compiles for XIAO_ESP32C3 (esp32 core 3.1.1). Not yet run on hardware. |
| PC processing server | `PC_Software/` (`start_server.bat`) | FastAPI + pycolmap. Tested end to end on synthetic scans. |
| Android app | `Phone_App/3DMeScanner/` | Kotlin/Compose/CameraX. Written without an SDK: not compiled yet. |

Key changes:
- **No endstops.** Reference = jog to the zero pose (camera above the foot) and send `ZERO`.
  Position is saved to flash and restored after reboot (`ref=RESTORED`); `RELEASE` clears it.
- Commands are in **axis degrees** (`MOVE <az> <pol>`, `WAIT` blocks until stopped). Replies are one line, `OK`/`ERR`.
- Step pulses from RMT hardware (FastAccelStepper) instead of AccelStepper.
- Motion refuses to run if TMC UART config fails (`ERR TMC`): on this board MS1/MS2 = UART address,
  so without UART the drivers default to 1/8 (addr 0) and 1/32 (addr 1) microsteps.
- Board v1.0 stays in use for now; redesign later (see Hardware/ECAD notes).
- **Arm 3D-Me 1.2 (pan-tilt)**: base joint 100 mm cycloidal 50:1, arm joint 80 mm cycloidal 30:1, both via
  16T:16T GT2 belts. CAD + measurements: `Hardware/CAD/3D-Me_1.2_mechanics.md`. Firmware v2.1.0 and the
  server config use these values. Both joints turn a full 360°. Phone lens position is an estimate (depends on how the phone is put in).

Hardware pin map (board v1.0.0, verified against the KiCad netlist):
- Azimuth = Motor 1 = U3, addr 0: EN D0, STEP D1, DIR D2
- Polar = Motor 2 = U2, addr 1: EN D3, STEP D9, DIR D8
- TMC UART TX D6 → 1k → bus ← RX D7; I2C SDA D4 / SCL D5; PCF8574 @ 0x20
- PCF8574: P6 = red LED, P7 = green LED (active low). P4/P5 (old endstops) and P0–P3 free.

**The sections below are the original June notes (v1 firmware) and are partly out of date.**

---

## What This Project Is

A commercial 3D foot scanner called **3D-Me**, built by Taylor Andonian (age 17).
The scanner rotates a foot on a turntable while a phone camera captures images for
photogrammetry-based 3D reconstruction. Goal: sell it as a product and file a patent.

Three phases:
1. **Phase 1 (current)** — Hardware + firmware. Get the robot working and controllable over WiFi.
2. **Phase 2** — Phone app (camera trigger + image capture).
3. **Phase 3** — PC software (photogrammetry processing → 3D model output).

---

## Hardware

**Microcontroller:** Seeed XIAO ESP32C3

**Motors:**
- Motor 1 (U3) — TMC2209 UART address 0 (MS1=GND, MS2=GND)
  - EN=D0, STEP=D1, DIR=D2
- Motor 2 (U2) — TMC2209 UART address 1 (MS1=3.3V, MS2=GND)
  - EN=D3, STEP=D9, DIR=D8

**I2C:** SDA=D4, SCL=D5
**TMC UART:** TX=D6 (GPIO21), RX=D7 (GPIO20) — Serial1, 115200 baud

**IO Expander:** PCF8574 on I2C
- P0 = Endstop M1
- P1 = Endstop M2
- P6 = LED Green
- P7 = LED Red

**Libraries required (install in Arduino IDE):**
- AccelStepper
- TMCStepper
- WiFi (built-in ESP32)
- WebServer (built-in ESP32)
- ESPmDNS (built-in ESP32)
- Preferences (built-in ESP32)
- HTTPClient (built-in ESP32)

---

## Firmware Architecture

All files live in `FootScanner/FootScanner/` (Arduino requires folder name = sketch name).

| File | What It Does |
|---|---|
| `pins.h` | All pin definitions, PCF8574 bit assignments, TMC addresses, network constants, defaults |
| `config_manager.h` | NVS (non-volatile storage) via Preferences library — saves settings across reboots |
| `io_expander.h` | PCF8574 driver — endstop reads, LED control, status helpers |
| `motor_controller.h` | Non-blocking stepper state machine + TMC2209 UART configuration |
| `cli_parser.h` | ASCII command dispatcher shared by Serial and TCP |
| `wifi_manager.h` | AP→STA fallback WiFi with mDNS (footscanner.local) |
| `tcp_server.h` | Single-client TCP CLI server on port 23 (telnet-compatible) |
| `web_ui.h` | 4-tab web interface: Terminal, Status, WiFi, OTA |
| `FootScanner.ino` | Main sketch — globals, setup(), loop(), CLIParser out-of-line methods |

**Non-blocking design:** `motors.update()`, `wifi.update()`, `tcp.update()`, `web.update()`
are all called every loop(). Nothing uses delay() during normal operation.

**Motor state machine states:**
MS_IDLE → MS_MOVING → MS_IDLE
MS_IDLE → MS_HOMING_APPROACH → MS_HOMING_BACKOFF → MS_HOMING_SLOW → MS_IDLE
MS_IDLE → MS_SCAN_MOVE → MS_SCAN_SETTLE → (repeat) → MS_IDLE

---

## Network / Access

| Method | Address |
|---|---|
| AP mode (setup) | Connect to WiFi "footscanner", password "scansetup", then go to 192.168.4.1 |
| STA mode (normal) | footscanner.local in browser, or whatever IP your router assigns |
| TCP CLI | telnet <ip> 23 (or PuTTY → Raw mode → port 23) |
| USB Serial | 115200 baud in Arduino Serial Monitor |

All four interfaces (AP web, STA web, TCP, USB Serial) accept the same commands.

---

## All CLI Commands

```
HOME [M1|M2]                 Home one or both axes (run this first)
MOVE <m1_steps> <m2_steps>   Absolute move in steps
JOG M1|M2 <steps>            Relative jog
STOP                         Decelerate to stop
ESTOP                        Immediate hard stop
POS                          Current position in steps
SCAN START [n] [settle_ms]   Start scan (n photos, default 36)
SCAN STOP                    Abort scan
SCAN STATUS                  Progress report
LED GREEN|RED ON|OFF         Control LEDs
ENDSTOPS                     Read endstop states
TMC STATUS                   TMC2209 UART diagnostics (test UART first)
TMC CURRENT <mA>             Set motor RMS current (100-2000)
TMC MICROSTEP <n>            Set microstep (1/2/4/8/16/32/64/128/256)
SET <key> <value>            Write a config value
GET <key>|ALL                Read config value(s)
WIFI STATUS                  Show WiFi mode, IP, SSID
WIFI SCAN                    Scan for nearby networks
WIFI CONNECT <ssid> <pass>   Connect to a network (reboots)
WIFI AP                      Switch to AP mode
STATUS                       Full system status
PING                         Returns PONG (confirm connection)
VERSION                      Firmware version + uptime
REBOOT                       Soft restart
FACTORY_RESET                Wipe all saved settings and restart
HELP                         Print command list
```

**Recommended first-boot test sequence:**
1. PING → should get PONG
2. VERSION → confirm fw=2.0.0
3. STATUS → check tmc_uart=OK and homed=NO
4. TMC STATUS → confirm both drivers respond on UART
5. ENDSTOPS → check M1 and M2 states
6. LED GREEN ON → confirm green LED lights
7. LED GREEN OFF
8. HOME → home both axes (watch physical movement)
9. POS → should read M1=0 M2=0
10. JOG M1 200 → small test move
11. SCAN START 4 500 → 4-position test scan

---

## Bugs Fixed During Development

These were all present in the original code and are now resolved:

**1. `cli` macro conflict**
Naming the CLIParser instance `cli` caused a compile error because Arduino ESP32 core
`#defines cli() portDISABLE_INTERRUPTS()`. Fixed by renaming the global to `parser`.

**2. TMC2209 UART not working**
The original code created `TMC2209Stepper` objects as local variables inside `initTMC()`.
They went out of scope the instant the function returned, destroying the UART connection.
Fixed by making `_tmc1` and `_tmc2` persistent class member variables in MotorController.

**3. Blocking motor moves**
All motor moves used `runToPosition()` which blocks the CPU. WiFi and TCP died during moves.
Fixed with AccelStepper non-blocking `run()` called in the update() state machine.

**4. Missing `#include <functional>`**
`tcp_server.h` used `std::function` without including `<functional>`. Added it.

**5. Password corruption via uppercase pipeline**
The web UI WiFi save routed through `execute()` which calls `toUpperCase()` — passwords
like "MyPass123" became "MYPASS123". Fixed with `saveWifiCreds()` bypass method.

**6. Dead code after return**
`delay()` and `ESP.restart()` appeared after a `return` statement in the WiFi CONNECT
handler. Removed.

**7. Unicode em dashes in string literals**
`—` characters in error strings are risky in the Arduino toolchain. Replaced with `--`.

---

## What Has NOT Been Tested Yet

The firmware compiles cleanly but has not been flashed and run on real hardware yet.
Everything below is untested and needs verification on the physical board:

- TMC2209 UART communication (this was the original sticking point — fixed in code but unverified)
- Endstop triggering and homing sequence
- Motor movement (steps, direction, speed)
- PCF8574 I2C communication
- WiFi AP mode and web UI
- WiFi STA mode and mDNS
- TCP CLI over telnet
- OTA firmware update
- Scan sequence with photo callbacks

**First thing to do when you have hardware:** flash and run `TMC STATUS`. If it returns
driver data, UART is working. If it returns zeros, there is still a wiring or address issue.

---

## File Organization

Project folder structure lives at `C:\Users\andon\Downloads\FootScanner\`.
See `PROJECT_ETIQUETTE.md` for the full etiquette guide.

Key rules:
- Active firmware lives in `Firmware\src\FootScanner\`
- Test sketches (UART test, endstop test, etc.) go in `Firmware\tests\<name>_YYYY-MM-DD\`
- Old/replaced firmware versions go in `Firmware\archive\<name>_YYYY-MM-DD\`
- Each archived version gets its own subfolder — never mix them

---

## Git & GitHub Status

- Git is installed on the machine (v2.34.1)
- Local repo initialized at `C:\Users\andon\Downloads\FootScanner\`
- Initial commit made: all firmware files, PowerShell scripts
- `.gitignore` created (excludes build output, KiCad backups, OS junk)
- **GitHub remote NOT yet connected** — still need to:
  1. Create account at github.com (if not done)
  2. Create new private repo named "FootScanner"
  3. Run `git remote add origin <url>` with the URL GitHub gives you
  4. Run `git push -u origin main` (or `master` — check which branch name git uses)
  5. Delete stale `.git\config.lock` file first (leftover from crashed session):
     `del "C:\Users\andon\Downloads\FootScanner\.git\config.lock"`

---

## Key Decisions Made

- **Non-blocking architecture** chosen over simple blocking code so WiFi stays responsive during motor moves
- **TCP port 23** chosen so standard telnet clients work without custom software
- **mDNS hostname** `footscanner.local` chosen so users don't need to remember an IP address
- **AP password** is `scansetup` (intentionally simple for first-time setup)
- **Repo is private** on GitHub — patent-sensitive project, do not make public
- **ECAD (KiCad) files** should be committed to Git; Fusion 360 files optional (Autodesk has its own cloud versioning)

---

## Next Steps (in order)

1. Delete `.git\config.lock` and finish connecting to GitHub
2. Flash firmware to the XIAO ESP32C3 and run first-boot test sequence above
3. Fix any hardware issues found during testing
4. Move tested firmware from archive to `Firmware\src\FootScanner\`
5. Build UART-only test sketch → put in `Firmware\tests\uart_test_2026-06-19\`
6. Begin Phase 2: phone app for camera triggering
7. Begin Phase 3: PC photogrammetry processing pipeline

---

*To bring a new AI session up to speed: upload this file and say "read my project notes."*
