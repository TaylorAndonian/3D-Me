# 3D-Me processing server (PC software)

Runs on the PC. The phone sends it photos, it plans the scan and builds the 3D model.

```
phone app ──photos + arm angles──▶  server  ──▶  model.glb
    │                                  ▲
    └──── MOVE / WAIT over TCP ──▶ arm (XIAO)
```

## Setup (Windows)

1. Install Python 3.11–3.13 from python.org (tick "Add to PATH").
2. Double-click `start_server.bat`. On the first run it creates `.venv` and installs everything.
3. Allow it through Windows Firewall when asked (private network).
4. In the phone app, set the server URL to `http://<this PC's IPv4>:8000` (the window prints it).
5. Open `http://localhost:8000/` to see scans and view models in the browser.

Manual alternative: `pip install -r requirements.txt` then `python -m threedme.server --config config.yaml`.

### Textured mesh (optional, recommended)
Without OpenMVS the server delivers a coloured **point cloud**. For a dense textured mesh:
download the OpenMVS Windows release from https://github.com/cdcseacave/openMVS/releases,
unzip it, and put that folder in `config.yaml` → `reconstruction.openmvs_bin_dir`.
The dashboard header shows whether OpenMVS was found.

## Before the first real scan
The arm geometry in `config.yaml` is measured from the 3D-Me 1.2 CAD (see
`Hardware/CAD/3D-Me_1.2_mechanics.md`). Two numbers depend on where the phone sits and must be
measured on the real arm:
- **`arm.radius_mm`** – phone lens to the arm-joint axis (CAD plate face is 144 mm, minus the phone).
- **`arm.camera_axial_mm`** – where the lens sits along the arm-joint axis, measured from the point
  above the base centre (negative = toward the arm-2 gearbox). These set the real-world scale.
- **Zero pose:** firmware `ZERO` = phone plate straight above the arm joint, camera looking down.
- **Phone rotation in the mount:** after the first scan the result may say
  "Phone appears rotated 90 deg in its mount: set arm.camera_roll_deg to 90". Do that once.
- **Foot position:** centre the foot on the point where the two joint axes cross (256.6 mm above the
  base plate in the CAD). With the lens offset along the arm, the camera aims about
  `camera_axial_mm` to the side of that point, so the foot still fills the frame.
- The sole can only be seen from about 35° below level (arm joint limit ±145°, the plate hits arm 1
  beyond ~153°).
- Keep a plain, evenly lit backdrop behind the foot: the leg detector looks for "not backdrop".

## How it works
| Step | Endpoint | What happens |
|---|---|---|
| 1 | `POST /sessions` | New scan + a discovery sweep (2 rings of 8 photos, clear of the leg) |
| 2 | `POST /sessions/{id}/photos` | Phone uploads each photo with the angles the arm *reported* |
| 3 | `POST /sessions/{id}/analyze` | Silhouettes → visual hull → leg cylinder (no-go zone) |
| 4 | `POST /sessions/{id}/plan` | Fibonacci sphere waypoints, minus unreachable and no-go, serpentine order |
| 5 | `POST /sessions/{id}/reconstruct` | Background job (see below) |
| 6 | `GET /sessions/{id}/model.glb` | Result |

**Reconstruction (`threedme/reconstruct.py`, `run_pipeline()`)**
- Matches only photos taken from nearby angles (known from the arm), so it is fast and avoids false matches on low-texture skin.
- `hybrid` (default): self-calibrating SfM, then snapped to the arm positions (real millimetres) and pulled toward them in bundle adjustment.
- `posed`: triangulate straight from arm poses (needs calibrated intrinsics in `camera.params`).
- `unposed`: plain SfM for hand-shot test sets.
- Then OpenMVS (if installed): densify → mesh → refine → texture → GLB.

Command line, no server: `python -m threedme.reconstruct photos/ out/ --poses poses.json`

## Tested here (synthetic scans, no hardware)
`tests/synth.py` renders a textured foot + leg from the planned arm poses (3D-Me 1.2 geometry).

| Test | Result |
|---|---|
| Standard scan (154 photos), focal 10% off (like phone EXIF), 0.3° random arm error | median surface error **0.31 mm**, cameras within 0.8 mm of truth |
| Same with **no** focal length at all | median **0.38 mm** |
| Full API flow (`python -m tests.test_server_flow`) | discovery → leg → plan → upload → GLB |
| Phone mounted rotated 90° | detected, suggests `camera_roll_deg: 90` |
| Leg detection from discovery photos | ankle within ~5 mm; tilt is not trusted at this short reach (axis assumed vertical, radius kept ≥ 60 mm) |

With the short arm the scan often splits into two pieces for structure-from-motion (top vs. sole).
The pipeline then uses the larger piece only to calibrate the lens and builds the model from the arm
poses. Real skin has far less texture than the test pattern; use good, even lighting.

## Testing without hardware
```
python tools/fake_arm.py --referenced          # pretends to be the arm on port 2323
python -m threedme.server --config config.yaml
python tools/sim_phone.py --arm 127.0.0.1:2323 --server http://127.0.0.1:8000
```
The Android app can also be pointed at `fake_arm.py` (`<pc-ip>:2323`) to rehearse a scan.
