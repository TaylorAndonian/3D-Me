"""Synthetic test of the v2 pipeline against the two real-world problems:
a cluttered room in the background and a foot that moves during the scan.

    python -m tests.test_motion --motion-mm 15 --rot-deg 3 [--clutter] [--no-masks]

The foot drifts smoothly (zero-mean, up to --motion-mm and --rot-deg) over the scan,
like a real leg held in the air. The room (--clutter) stays fixed. Scores the sparse
model against the true foot surface in millimetres.
"""
import argparse, json, logging, math
from pathlib import Path
import numpy as np
import cv2

from threedme.config import load_config
from threedme.planner import plan_rings
from threedme.kinematics import pose_from_motor
from threedme.reconstruct import run_pipeline
from tests import synth

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="test_output/motion")
ap.add_argument("--quality", default="quick")
ap.add_argument("--motion-mm", type=float, default=15.0)
ap.add_argument("--rot-deg", type=float, default=3.0)
ap.add_argument("--clutter", action="store_true")
ap.add_argument("--no-masks", action="store_true", help="v1 behaviour: use the whole photo")
ap.add_argument("--sigma-mm", type=float, default=None, help="override pose_prior_sigma_mm")
a = ap.parse_args()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

cfg = load_config("config.yaml")
cfg.reconstruction.masking = False                  # synthetic masks are exact; given below
if a.sigma_mm is not None:
    cfg.reconstruction.pose_prior_sigma_mm = a.sigma_mm
W, H, F = 800, 600, 420.0
cfg.camera.params = f"{F * 1.05},{W/2},{H/2},0"       # 5 % focal error, like phone EXIF
plan = plan_rings(cfg, a.quality)
N = len(plan["waypoints"])
out = Path(a.out); img_dir = out / "images"; mask_dir = out / "masks"
img_dir.mkdir(parents=True, exist_ok=True); mask_dir.mkdir(parents=True, exist_ok=True)


def motion(k):
    """Smooth zero-mean drift of the foot over the scan (index k of N)."""
    u = 2 * math.pi * k / N
    t = a.motion_mm / 1000 * np.array([math.sin(1.3 * u), 0.6 * math.sin(0.7 * u + 1), 0.4 * math.sin(2.1 * u + 2)])
    th = math.radians(a.rot_deg) * math.sin(0.9 * u + 0.5)
    c, s = math.cos(th), math.sin(th)
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1]]), t


poses = {}
for k, w in enumerate(plan["waypoints"]):
    name = f"wp_{k:03d}.jpg"
    poses[name] = pose_from_motor(w["motor_1_deg"], w["motor_2_deg"], cfg.arm)
    if not (img_dir / name).exists():
        img, m = synth.render(poses[name], W, H, F, motion=motion(k), clutter=a.clutter, return_mask=True)
        cv2.imwrite(str(img_dir / name), cv2.cvtColor(img, cv2.COLOR_RGB2BGR), [cv2.IMWRITE_JPEG_QUALITY, 93])
        m = cv2.erode(m.astype(np.uint8) * 255, np.ones((5, 5), np.uint8))
        cv2.imwrite(str(mask_dir / f"{name}.png"), m)
print("images:", N)

res = run_pipeline(img_dir, out / ("work_nomask" if a.no_masks else "work"), cfg, poses=poses, dense=False,
                   mask_dir=None if a.no_masks else mask_dir,
                   progress=lambda s, f: print(f"[{f*100:5.1f}%] {s}", flush=True))
import pycolmap
rec = pycolmap.Reconstruction(str(Path(res.workspace) / "sparse" / "final"))
xyz = np.array([p.xyz for p in rec.points3D.values()])
d_raw = synth.surface_distance(xyz) * 1000
xyz_icp = synth.icp_to_truth(xyz)          # remove the leftover rigid offset (frame = foot's average pose)
d = synth.surface_distance(xyz_icp) * 1000
print(json.dumps({k: v for k, v in res.to_dict().items() if k not in ("workspace",)}, indent=1))
on_foot = (d < 5).mean() * 100
print(f"before rigid fit: median {np.median(d_raw):.2f} mm")
print(f"points {len(xyz)}  surface error mm: median {np.median(d):.2f}  p90 {np.percentile(d, 90):.2f}  "
      f"within 5 mm of the true foot: {on_foot:.0f}%")
