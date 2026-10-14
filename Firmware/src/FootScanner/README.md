# FootScanner firmware v2.1.0 (XIAO ESP32-C3, Controller Board v1.0.0, arm 3D-Me 1.2)

Complete rewrite for the current board. **Endstops are not used.**

## Build & flash
- Arduino IDE 2 → Boards Manager: **esp32 by Espressif** (3.x). Board: **XIAO_ESP32C3**.
- Library Manager: **FastAccelStepper** and **TMCStepper**.
- Open `FootScanner.ino`, upload over USB.
- Prebuilt: `Firmware/releases/v2.1.0/FootScanner_v2.1.0.bin` (app image, for OTA / web update)
  and `FootScanner_v2.1.0_merged.bin` (full flash at offset 0x0 with esptool or a web flasher).
- After the first USB flash you can update over WiFi: Arduino IDE network port
  (`footscanner.local`), or upload the `.bin` on the web page.

## First-time setup
1. Power the board (24 V) and USB. Serial monitor at 115200 should show `TMC2209 OK(...)` for both axes.
   If you see `TMC2209 FAULT`, motion is refused on purpose — see "Why TMC must pass".
2. No WiFi saved → it starts an access point **FootScanner-XXXX**, password **scansetup**.
   Join it, open http://192.168.4.1, enter your WiFi under "WiFi". It reboots and joins.
3. Then use http://footscanner.local/ (or the IP printed on serial).
4. **Set the reference:** jog the arm to its zero pose, then press **Set zero here** (or send `ZERO`).
   Zero pose = the phone plate (arm segment 2) straight **above** the arm joint, camera looking
   down, and the base at whatever position you mark as 0. The position survives reboots
   (`ref=RESTORED`) unless the motors were released or moved by hand.
5. **Check directions** with small jogs (from the zero pose):
   - `JOG AZ 10` must turn the base **counter-clockwise seen from above**.
   - `JOG POL 10`: stand at the foot position and look at the arm-2 gearbox; the phone plate must
     swing **counter-clockwise** (its top moves to your left).
   Cycloidal reducers reverse direction, so expect to need `SET az.invert 1` / `SET pol.invert 1`.
6. Defaults already match 3D-Me 1.2 (saved in flash once changed):
   `az.ratio 50` (base: 16T:16T belt into the 100 mm cycloidal, 50:1),
   `pol.ratio 30` (arm: 16T:16T belt into the 80 mm cycloidal, 30:1),
   limits `pol` −145..145 (the plate hits arm 1 past ~153°), `az` −185..185,
   speed `SET speed 30` (deg/s), `SET accel 60`, motor current `SET current 600` (mA —
   raise toward the motor's rating if it skips; the 37 mm NEMA 17 is usually ~1 A max).

## Axes
| Motor | Driver | UART addr | Axis | Pins (EN/STEP/DIR) |
|---|---|---|---|---|
| 1 | U3 TMC_1 | 0 | azimuth = base joint (100 mm cycloidal 50:1) | D0 / D1 / D2 |
| 2 | U2 TMC_2 | 1 | polar = arm joint (80 mm cycloidal 30:1) | D3 / D9 / D8 |

Angles are **axis degrees** (after the gearbox). The firmware converts with
`steps/deg = 200 × microsteps × ratio / 360` (16 µsteps: base 50:1 → 444.4 steps/deg,
arm 30:1 → 266.7 steps/deg). At 30°/s the base motor turns 250 rpm (13.3 kHz step rate).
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
