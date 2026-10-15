"""End-to-end check on a synthetic scan: python -m tests.test_reconstruct [--unknown-intrinsics] [--noise-mm N]"""
import argparse, json, logging, sys, time
from pathlib import Path
import numpy as np

from threedme.config import load_config
from threedme.planner import plan_rings, plan_scan
from threedme.kinematics import pose_from_motor
from threedme.reconstruct import run_pipeline
from tests import synth

ap = argparse.ArgumentParser()
ap.add_argument("--out", default="test_output/recon")
ap.add_argument("--quality", default="quick")
ap.add_argument("--unknown-intrinsics", action="store_true")
ap.add_argument("--focal-error", type=float, default=None,
                help="start from a focal length off by this fraction (like phone EXIF), e.g. 0.1")
ap.add_argument("--noise-deg", type=float, default=0.0, help="arm angle error, degrees (1-sigma)")
ap.add_argument("--mode", default="auto")
ap.add_argument("--pattern", default=None, help="rings or sphere (default: config)")
ap.add_argument("--flip", default="", help="simulate a reversed axis on the real arm: az, pol or az,pol")
a = ap.parse_args()
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")

cfg = load_config("config.yaml")
W, H, F = 800, 600, 420.0
if a.focal_error is not None:
    cfg.camera.params = f"{F * (1 + a.focal_error)},{W/2},{H/2},0"
elif not a.unknown_intrinsics:
    cfg.camera.params = f"{F},{W/2},{H/2},0"
pattern = a.pattern or cfg.scan.pattern
plan = plan_rings(cfg, a.quality) if pattern == "rings" else plan_scan(cfg, quality=a.quality)
f1 = -1 if "az" in a.flip else 1
f2 = -1 if "pol" in a.flip else 1
out = Path(a.out); img_dir = out / "images"
rng = np.random.default_rng(0)
true_poses, cmd_poses = {}, {}
if not img_dir.exists():
    img_dir.mkdir(parents=True)
for k, w in enumerate(plan["waypoints"]):
    name = f"wp_{k:03d}.jpg"
    m1_t = w["motor_1_deg"] + rng.normal(0, a.noise_deg)
    m2_t = w["motor_2_deg"] + rng.normal(0, a.noise_deg)
    true_poses[name] = pose_from_motor(f1 * m1_t, f2 * m2_t, cfg.arm)
    cmd_poses[name] = pose_from_motor(w["motor_1_deg"], w["motor_2_deg"], cfg.arm)
    if not (img_dir / name).exists():
        import cv2
        cv2.imwrite(str(img_dir / name), cv2.cvtColor(synth.render(true_poses[name], W, H, F), cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 93])
print("images:", len(true_poses))
res = run_pipeline(img_dir, out / "work", cfg, poses=cmd_poses, mode=a.mode, dense=False,
                   progress=lambda s, f: print(f"[{f*100:5.1f}%] {s}", flush=True))
import pycolmap
rec = pycolmap.Reconstruction(str(out / "work" / "sparse" / "final"))
xyz = np.array([p.xyz for p in rec.points3D.values()])
d = synth.surface_distance(xyz) * 1000
cam = list(rec.cameras.values())[0]
print(json.dumps(res.to_dict(), indent=1))
print("camera:", cam.model, np.round(cam.params, 3))
print(f"points {len(xyz)}  surface error mm: median {np.median(d):.2f}  p90 {np.percentile(d,90):.2f}  max {d.max():.1f}")
err_true = [np.linalg.norm(rec.find_image_with_name(n).projection_center() - true_poses[n].center) * 1000
            for n in true_poses if rec.find_image_with_name(n) is not None and rec.find_image_with_name(n).has_pose]
print(f"camera centre vs truth mm: mean {np.mean(err_true):.2f} max {np.max(err_true):.2f}")
