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

After an update, `start_server.bat` re-installs packages once (v0.5 adds `rembg` for masks).

Manual alternative: `pip install -r requirements.txt` then `python -m threedme.server --config config.yaml`.

### Textured mesh (optional, recommended)
Without OpenMVS the server delivers a coloured **point cloud**. For a dense textured mesh:
download the OpenMVS Windows release from https://github.com/cdcseacave/openMVS/releases,
unzip it, and put that folder in `config.yaml` → `reconstruction.openmvs_bin_dir`.
The dashboard header shows whether OpenMVS was found.

## Before the first real scan
The arm geometry in `config.yaml` is measured from the 3D-Me 1.2 CAD (see
`Hardware/CAD/3D-Me_1.2_mechanics.md`). The lens position (`arm.radius_mm` 135 mm,
`arm.camera_axial_mm` −100 mm) is an estimate, since it depends on how the phone is put in.
- **Zero pose:** firmware `ZERO` = arm straight down, camera under the sole looking up, toes toward the
  back of the arm.
- **Scan pattern** (`scan.pattern: rings`, default): one photo of the sole; then the arm rises in steps and
  at each step the base turns a full circle, alternating direction (−180→+180, then +180→−180) so the cable
  never winds; from arm 90° the base stays within ±100° (away from the leg) and sweeps back and forth while
  the arm rises to 180°; one photo on top; then home. Presets (with toe/heel end caps): quick 50, standard 97, fine 199 photos.
- **Axis directions:** each scan checks the photos against the arm angles; if the base or arm turns the
  other way, the result says which of `az.invert` / `pol.invert` to flip (and corrects that scan).
- **Phone rotation in the mount:** after the first scan the result may say
  "Phone appears rotated 90 deg in its mount: set arm.camera_roll_deg to 90". Do that once.
- **Foot position:** centre the foot on the point where the two joint axes cross (256.6 mm above the
  base plate in the CAD). With the lens offset along the arm, the camera aims about
  `camera_axial_mm` to the side of that point, so the foot still fills the frame.
- Both joints turn a full circle, so the planner also shoots from directly under the sole.
- A plain backdrop still helps (masks are cleaner, and the leg detector looks for "not backdrop"), but
  v2 no longer needs it for reconstruction.

## How it works
| Step | Endpoint | What happens |
|---|---|---|
| 1 | `POST /sessions` | New scan (no discovery sweep with the `rings` pattern) |
| 2 | `POST /sessions/{id}/photos` | Phone uploads each photo with the angles the arm *reported* |
| 3 | `POST /sessions/{id}/analyze` | Silhouettes → visual hull → leg cylinder (no-go zone) |
| 4 | `POST /sessions/{id}/plan` | Fibonacci sphere waypoints, minus unreachable and no-go, serpentine order |
| 5 | `POST /sessions/{id}/reconstruct` | Background job (see below) |
| 6 | `GET /sessions/{id}/model.glb` | Result |

**Reconstruction v2 (`threedme/reconstruct.py`, `run_pipeline()`)** — the photos decide, the arm only hints.

A foot held in the air always moves a little, and the room behind it does not. v1 trusted the arm
and matched the whole photo, so it locked onto the room and the foot smeared. v2 follows what
the established tools (Meshroom, 3DF Zephyr, Artec Studio, RealityScan turntable workflows;
COLMAP `pose_prior_mapper`) do:

1. **Mask the background** (`threedme/masks.py`): every photo is cut down to the foot (U²-Net via
   `rembg`, ~0.6 s/photo, model downloads once). Cameras are then solved *relative to the foot*, so
   rigid foot movement is absorbed automatically.
2. **Photos first:** plain structure-from-motion on the masked photos. Pairs to match = nearby
   viewpoints (from the arm) + each photo with the next 4 taken.
3. **Arm as a soft hint:** used to stitch SfM pieces together (e.g. top vs. sole), for metric scale,
   and as a weak position prior in bundle adjustment (`pose_prior_sigma_mm: 20`, Cauchy loss, so a
   wrong arm position is ignored, not obeyed). Axis directions and phone roll are still checked.
4. **Ankle bending (non-rigid):** robust bundle adjustment; photos that still don't fit are left out.
5. **Foot-motion report:** `result.json` → `foot_motion_mm` and `result/motion.json` (per photo) show
   how far the foot wandered during the scan.
6. OpenMVS (if installed) densifies **inside the masks only**, then mesh → refine → texture → GLB.

Modes: `auto`/`guided` (default with arm poses) and `photos` (ignore the arm; arbitrary scale).
Old names `hybrid`/`posed`/`unposed` still work.

Command line, no server: `python -m threedme.reconstruct photos/ out/ --poses poses.json`

## Tested here (synthetic scans, no hardware)
`tests/synth.py` renders a textured foot + leg from the planned arm poses (3D-Me 1.2 geometry).

| Test | Result |
|---|---|
| Standard scan (173 photos, full-circle joints), focal 10% off (like phone EXIF), 0.3° random arm error | median surface error **0.27 mm**, cameras within 0.6 mm of truth |
| Same with **no** focal length at all | median **0.38 mm** |
| Full API flow (`python -m tests.test_server_flow`) | session → plan → upload → GLB |
| Ring pattern, standard (77 photos), focal 10% off, 0.3° arm error | median surface error **0.41 mm** |
| Same with the arm direction reversed on the "real" arm | detected (`pol.invert`), corrected, **0.31 mm** |
| Phone mounted rotated 90° | detected, suggests `camera_roll_deg: 90` |
| **v2, foot moving** 15 mm / 3° during a standard scan, cluttered room (`tests.test_motion`) | median **0.42 mm** (v1 on the same photos: 0.86 mm) |
| **v2, foot moving** 30 mm / 6° | median **0.74 mm**, 99 % of points within 5 mm (v1: 1.69 mm, 80 %) |
| v2, foot still, cluttered room | median **0.23 mm** |
| Leg detection from discovery photos | ankle within ~5 mm; tilt is not trusted at this short reach (axis assumed vertical, radius kept ≥ 60 mm) |

With the short arm the scan often splits into pieces for structure-from-motion (top vs. sole).
v2 puts the pieces together with the arm positions, then lets the photos refine everything.
Model scale comes from how far the camera moved between consecutive photos (unbiased even when
the foot drifts); fitting the whole scan to the arm at once was 3 % off with a 3° foot rotation. Real skin has far less texture than the test pattern; use good, even lighting.

## Testing without hardware
```
python tools/fake_arm.py --referenced          # pretends to be the arm on port 2323
python -m threedme.server --config config.yaml
python tools/sim_phone.py --arm 127.0.0.1:2323 --server http://127.0.0.1:8000
```
The Android app can also be pointed at `fake_arm.py` (`<pc-ip>:2323`) to rehearse a scan.
