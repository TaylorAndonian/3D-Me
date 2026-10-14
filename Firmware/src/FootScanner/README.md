# FootScanner firmware v2.0.0 (XIAO ESP32-C3, Controller Board v1.0.0)

Complete rewrite for the current board. **Endstops are not used.**

## Build & flash
- Arduino IDE 2 → Boards Manager: **esp32 by Espressif** (3.x). Board: **XIAO_ESP32C3**.
- Library Manager: **FastAccelStepper** and **TMCStepper**.
- Open `FootScanner.ino`, upload over USB.
- Prebuilt: `Firmware/releases/v2.0.0/FootScanner_v2.0.0.bin` (app image, for OTA / web update)
  and `FootScanner_v2.0.0_merged.bin` (full flash at offset 0x0 with esptool or a web flasher).
- After the first USB flash you can update over WiFi: Arduino IDE network port
  (`footscanner.local`), or upload the `.bin` on the web page.

## First-time setup
1. Power the board (24 V) and USB. Serial monitor at 115200 should show `TMC2209 OK(...)` for both axes.
   If you see `TMC2209 FAULT`, motion is refused on purpose — see "Why TMC must pass".
2. No WiFi saved → it starts an access point **FootScanner-XXXX**, password **scansetup**.
   Join it, open http://192.168.4.1, enter your WiFi under "WiFi". It reboots and joins.
3. Then use http://footscanner.local/ (or the IP printed on serial).
4. **Set the reference:** jog the arm to its zero pose (camera straight above the foot,
   pointing down), then press **Set zero here** (or send `ZERO`). The position survives reboots
   (`ref=RESTORED`) unless the motors were released or moved by hand.
5. Set your mechanics once (saved in flash):
   `SET az.ratio 5.18`, `SET pol.ratio 5.18` (gearbox ratios), `SET az.invert 1` if an axis runs
   backwards, limits `SET pol.min 0`, `SET pol.max 180`, `SET az.min -185`, `SET az.max 185`,
   speed `SET speed 30` (deg/s), `SET accel 60`, motor current `SET current 600` (mA).

## Axes
| Motor | Driver | UART addr | Axis | Pins (EN/STEP/DIR) |
|---|---|---|---|---|
| 1 | U3 TMC_1 | 0 | azimuth (around the foot) | D0 / D1 / D2 |
| 2 | U2 TMC_2 | 1 | polar (over the top / under the sole) | D3 / D9 / D8 |

Angles are **axis degrees** (after the gearbox). The firmware converts with
`steps/deg = 200 × microsteps × ratio / 360` (16 µsteps, 5.18:1 → 46.0 steps/deg).
Step pulses come from the C3's RMT hardware (FastAccelStepper), so WiFi traffic can't cause missed steps.
Moves are coordinated: both axes start and finish together.

## Why TMC must pass
On this board MS1/MS2 also set the UART address, so each driver powers up in a *different*
microstep mode (address 0 → 1/8, address 1 → 1/32). The firmware programs 16 µsteps over UART and
reads it back. If that fails, one axis would move 2–4× the wrong distance, so `MOVE` answers
`ERR TMC`. Fix the UART (check R1 = 1 kΩ, 24 V present, drivers seated) and send `TMC INIT`.
`SET tmc_override 1` bypasses this for bench testing only.

## LEDs (PCF8574 P6 red, P7 green)
green solid = ready · green fast blink = moving · green slow blink = position restored after reboot ·
red slow blink = no reference (send ZERO) · red solid = driver fault · red/green alternating = WiFi setup AP.

## Protocol
See `PROTOCOL.md` in the project root. Quick test from a PC: `telnet footscanner.local 23`, then `HELP`.

## Notes for the next board revision
- The PCF8574 INT line (D10) has no pull-up; it is unused.
- J3/J4 (old endstops) and PCF P0–P5 are free for a light ring or a camera trigger.
- GPIO8/GPIO9 (polar DIR/STEP) are boot strapping pins — fine with the XIAO pull-ups, but avoid them on v1.1.
