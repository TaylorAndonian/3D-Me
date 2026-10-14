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
- **Measure `arm.radius_mm`** (scan centre to the phone lens). It sets the real-world scale.
- **Zero pose:** the server assumes firmware `ZERO` = camera directly above the foot looking down
  (polar 0, azimuth 0). If your arm's zero is elsewhere, set `offset_deg` for that axis.
- **Phone rotation in the mount:** after the first scan the result says e.g.
  "Phone appears rotated 90 deg in its mount: set arm.camera_roll_deg to 90". Do that once.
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
`tests/synth.py` renders a textured foot + leg from the planned arm poses.

| Test | Result |
|---|---|
| Unknown focal length + 0.5° random arm error, 84 photos | median surface error **0.44 mm**, cameras within 1.5 mm of truth |
| Full API flow (`python -m tests.test_server_flow`) | 97 photos → GLB in ~50 s (CPU) |
| Phone mounted rotated 90° | detected, suggests `camera_roll_deg: 90` |
| Leg detection from discovery photos | axis within ~8°, radius over-estimated (safe side) |

Real skin has far less texture than the test pattern; expect fewer points and use good, even lighting.
Flat test targets still fail (no parallax) — validate with real 3D objects.

## Testing without hardware
```
python tools/fake_arm.py --referenced          # pretends to be the arm on port 2323
python -m threedme.server --config config.yaml
python tools/sim_phone.py --arm 127.0.0.1:2323 --server http://127.0.0.1:8000
```
The Android app can also be pointed at `fake_arm.py` (`<pc-ip>:2323`) to rehearse a scan.
