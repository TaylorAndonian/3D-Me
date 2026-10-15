# FootScanner firmware v2.2.0 (XIAO ESP32-C3, Controller Board v1.0.0, arm 3D-Me 1.2)

Complete rewrite for the current board. **Endstops are not used. The TMC2209 UART is not used**: both drivers run standalone (step/dir).

## Build & flash
- Arduino IDE 2 → Boards Manager: **esp32 by Espressif** (3.x). Board: **XIAO_ESP32C3**.
- Library Manager: **FastAccelStepper** (TMCStepper is no longer needed).
- Open `FootScanner.ino`, upload over USB.
- Prebuilt: `Firmware/releases/v2.2.0/FootScanner_v2.2.0.bin` (app image, for OTA / web update)
  and `FootScanner_v2.2.0_merged.bin` (full flash at offset 0x0 with esptool or a web flasher).
- After the first USB flash you can update over WiFi: Arduino IDE network port
  (`footscanner.local`), or upload the `.bin` on the web page.

## First-time setup
1. Power the board (24 V) and USB. Set each driver's motor current with its **VREF potentiometer**
   (TMC2209: I_rms ≈ VREF × 0.71 A/V; start around 0.8–1.0 V and raise if the motor skips).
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
   limits −185..185 on both joints (full circle),
   microsteps `az.microsteps 8`, `pol.microsteps 32` (from the MS pins, see below), speed `SET speed 30` (deg/s), `SET accel 60`.

## Axes
| Motor | Driver | UART addr | Axis | Pins (EN/STEP/DIR) |
|---|---|---|---|---|
| 1 | U3 TMC_1 | 0 | azimuth = base joint (100 mm cycloidal 50:1) | D0 / D1 / D2 |
| 2 | U2 TMC_2 | 1 | polar = arm joint (80 mm cycloidal 30:1) | D3 / D9 / D8 |

Angles are **axis degrees** (after the gearbox). The firmware converts with
`steps/deg = 200 × microsteps × ratio / 360` (base 1/8, 50:1 → 222.2 steps/deg;
arm 1/32, 30:1 → 533.3 steps/deg). At 30°/s that is 6.7 kHz and 16 kHz step rates.
Step pulses come from the C3's RMT hardware (FastAccelStepper), so WiFi traffic can't cause missed steps.
Moves are coordinated: both axes start and finish together.

## Drivers: standalone step/dir (no UART)
On board v1.0 the MS1/MS2 pins (which were meant as UART address pins) set each driver's microstep mode:
| Driver | MS1 | MS2 | Microsteps | Setting |
|---|---|---|---|---|
| U3, motor 1, azimuth | GND | GND | 1/8 | `az.microsteps 8` |
| U2, motor 2, polar | 3V3 | GND | 1/32 | `pol.microsteps 32` |

If a jumper or driver changes, set the matching value (`SET az.microsteps 16` …) or the angles are wrong by
that factor. Quick check: from zero, `JOG AZ 90` must turn the base exactly a quarter turn.
Current comes from the VREF pot, mode is stealthChop. `TMC` just reports this configuration.

## LEDs (PCF8574 P6 red, P7 green)
green solid = ready · green fast blink = moving · green slow blink = position restored after reboot ·
red slow blink = no reference (send ZERO) · red/green alternating = WiFi setup AP.

## Protocol
See `PROTOCOL.md` in the project root. Quick test from a PC: `telnet footscanner.local 23`, then `HELP`.

## Notes for the next board revision
- The PCF8574 INT line (D10) has no pull-up; it is unused.
- J3/J4 (old endstops) and PCF P0–P5 are free for a light ring or a camera trigger.
- GPIO8/GPIO9 (polar DIR/STEP) are boot strapping pins — fine with the XIAO pull-ups, but avoid them on v1.1.
