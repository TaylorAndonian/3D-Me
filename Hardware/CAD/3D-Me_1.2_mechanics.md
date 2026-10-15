# 3D-Me 1.2 — mechanics, measurements and parts

*2026-10-14. Measured from `STEP/3D-Me_1.2/3D-ME_1.2_v2.step` and the part STLs.*
*These numbers feed `PC_Software/config.yaml` and the firmware defaults (`Firmware/src/FootScanner/settings.h`).*

## Layout
A two-joint **pan-tilt** arm:

1. **Base joint (azimuth, firmware motor 1)**: 100 mm cycloidal reducer, vertical axis, on the base plate.
   **Arm segment 1** bolts to its output and runs out about 270 mm, then up.
2. **Arm joint (polar, firmware motor 2)**: 80 mm cycloidal reducer on top of arm segment 1, horizontal axis.
   **Arm segment 2** hangs from it as an L. Its flat plate holds the phone, facing the joint axis.

The arm-joint axis passes through the base axis. That crossing point is the **scan centre**:
256.6 mm above the top of the base plate. Put the middle of the foot there.

## Drive train and ratios
| Joint | Motor (per CAD) | Belt stage | Reducer | Total ratio | Firmware |
|---|---|---|---|---|---|
| Base / azimuth | NEMA 17, 37 mm | GT2 16T → 16T (1:1) | 100 mm cycloidal: 51 pins, 50-lobe discs (×2) | **50:1** | `az.ratio 50` |
| Arm / polar | NEMA 17, 60 mm | GT2 16T → 16T (1:1) | 80 mm cycloidal: 30-lobe disc | **30:1** | `pol.ratio 30` |

The lobe and pin counts were counted from the disc and pin-ring STLs. The CAD shows a 42.3 × 42.3 × ~64 mm
motor on the arm joint, so the 60 mm motor goes there and the 37 mm one drives the base.
Cycloidal reducers turn the output backwards relative to the input. Check each axis direction with `JOG` and
set `az.invert` / `pol.invert` as needed (see the firmware README).

Steps per output degree at 16 µsteps: base 444.4, arm 266.7.

### Belts (16T GT2 pulleys at both ends, pitch diameter 10.19 mm)
Centre distance for a closed loop with equal pulleys: C = (L − 16 × 2 mm) / 2.

| Belt as listed | Length L | Motor-to-input centre distance |
|---|---|---|
| "M2-180" (GT2, 180 mm closed loop) | 180 mm | **74 mm** |
| "200-6" (GT2, 200 mm, 6 mm wide) | 200 mm | **84 mm** |

## Measured geometry
| Quantity | Value | Where it's used |
|---|---|---|
| Scan centre height above base plate | 256.6 mm | foot placement |
| Base reducer | Ø100 mm, 76.6 mm tall | — |
| Arm reducer | 80 × 80 × 44 mm, axis 256.6 mm up | — |
| Arm-2 phone plate face → arm-joint axis | 144.1 mm (outer face 165 mm) | `arm.radius_mm` = 144 − phone ≈ **135** (estimate) |
| Arm-2 plate extent along the joint axis | −190 … −62 mm from the scan centre | `arm.plate_axial_mm` |
| Joint travel | full 360° on both joints | firmware limits ±185°, server ±180° |
| Arm segment 1 | 275 × 100 × 220 mm | — |
| Arm segment 2 | 174 × 80 × 205 mm | — |
| PCB holder | 61 × 110 × 5 mm | — |

CAD note: in the exported assembly (`3D-ME_1.2_v2`), with the plate pointing straight down, its outer face
(165 mm from the axis, lowest point z = 91.6 mm) overlaps the top of arm segment 1's flat run (z = 96.3 mm)
by about 5 mm. The real arm turns a full circle, so this is a difference between the model and the build.

## Estimates and checks
- **Lens position** depends on how the phone is put in: estimates `radius_mm` 135, `camera_axial_mm` −100.
- **Phone orientation** in its mount: the server measures it on every scan and corrects for it.
- Joint directions: check once with `JOG` (see the firmware README).

## Parts list (non-printed)
| Qty | Part | Use |
|---|---|---|
| 4 | 2020 aluminium extrusion, 165 mm | base frame |
| 4 | 2020 90° corner bracket | base frame |
| 1 | NEMA 17 stepper, 60 mm body | arm joint (polar) |
| 1 | NEMA 17 stepper, 37 mm body | base joint (azimuth) |
| 4 | GT2 16-tooth pulley, 5 mm bore | 2 per belt stage (motor + reducer input) |
| 2 | 5 mm D-shaft, 50 mm | reducer input shafts |
| 1 | GT2 closed belt, 180 mm ("M2-180") | one belt stage, 74 mm centres |
| 1 | GT2 closed belt, 200 mm × 6 mm ("200-6") | other belt stage, 84 mm centres |
| 1 | 3D-Me controller board v1.0 + XIAO ESP32-C3 + 2× TMC2209 | `Hardware/ECAD` |

## Printed parts
All in `STL/printed_parts/3D-Me_1.2/` (STEP and Fusion files in the matching folders):
- `Arm_Segment_1_v1`, `Arm_Segment_2_v1`, `PCB_holder_v2` (v1 kept for history)
- `Cycloidal_100mm_50to1/`: carrier_rear_plate, disc ×2, eccentric_shaft, front_plate, mid_pin_ring,
  motor_mount, output_flange_v2, rear_cup, washer_end, washer_mid
- `Cycloidal_80mm_30to1/`: back_plate, cam_b, disc, front_retainer, housing, input_shaft, motor_mount,
  output_flange, rear_ring, roller sleeves (3.6 / 3.9 / 6.5), shaft_spacer
- `3D-ME_1.2_v2` is the full assembly, for reference only.
