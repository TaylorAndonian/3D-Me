"""Find the leg in the discovery sweep and turn it into a no-go model.

1. Silhouettes: the scanner has a plain backdrop, so anything that differs strongly
   from the border colour of each photo is foot or leg.
2. Visual hull: carve a voxel grid with the silhouettes using the known arm poses.
3. Leg: slice the hull horizontally from the top down. The leg is the narrow column
   at the top; the slice where the cross-section suddenly widens is the ankle.
   Fit a line through the slice centroids and take a generous radius.

If anything looks wrong the caller falls back to the default leg model, which is
deliberately conservative.
"""
from __future__ import annotations

from dataclasses import dataclass
import logging
import math
from pathlib import Path

import cv2
import numpy as np

from .config import Config
from .kinematics import Pose
from .planner import LegModel

log = logging.getLogger("threedme.analyze")


@dataclass
class Intrinsics:
    f: float
    cx: float
    cy: float


def _read(path) -> np.ndarray | None:
    # COLMAP ignores EXIF orientation, so we must too, or the two disagree on "up".
    return cv2.imread(str(path), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)


def guess_intrinsics(image_path: Path, cfg: Config) -> Intrinsics:
    img = _read(image_path)
    h, w = img.shape[:2]
    if cfg.camera.params:
        p = [float(x) for x in cfg.camera.params.split(",")]
        return Intrinsics(p[0], p[1], p[2])
    try:
        import pycolmap
        cam = pycolmap.infer_camera_from_image(str(image_path))
        return Intrinsics(float(cam.focal_length), float(cam.principal_point_x), float(cam.principal_point_y))
    except Exception:
        return Intrinsics(1.2 * max(w, h), w / 2, h / 2)


def silhouette(img_bgr: np.ndarray) -> np.ndarray:
    """Foreground mask (uint8 0/255) assuming a plain, roughly uniform backdrop."""
    small = cv2.GaussianBlur(img_bgr, (5, 5), 0)
    lab = cv2.cvtColor(small, cv2.COLOR_BGR2LAB).astype(np.float32)
    h, w = lab.shape[:2]
    b = max(4, min(h, w) // 40)
    border = np.concatenate([lab[:b].reshape(-1, 3), lab[-b:].reshape(-1, 3),
                             lab[:, :b].reshape(-1, 3), lab[:, -b:].reshape(-1, 3)])
    # The leg may touch the top border: use the dominant border colour, not the mean.
    bg = np.median(border, axis=0)
    dist = np.linalg.norm(lab - bg, axis=2)
    dist8 = np.clip(dist * 2, 0, 255).astype(np.uint8)
    thr, mask = cv2.threshold(dist8, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    if thr < 12:                                   # nearly uniform image: nothing there
        return np.zeros_like(mask)
    k = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (9, 9))
    mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, k)
    mask = cv2.morphologyEx(mask, cv2.MORPH_OPEN, k)
    n, lab_cc, stats, _ = cv2.connectedComponentsWithStats(mask)
    if n > 1:                                      # keep the biggest blob
        keep = 1 + int(np.argmax(stats[1:, cv2.CC_STAT_AREA]))
        mask = np.where(lab_cc == keep, 255, 0).astype(np.uint8)
    return mask


def carve(images: list[tuple[np.ndarray, Pose]], K: Intrinsics, half_size: float, voxel: float):
    n = int(2 * half_size / voxel)
    ax = (np.arange(n) + 0.5) * voxel - half_size
    X, Y, Z = np.meshgrid(ax, ax, ax, indexing="ij")
    pts = np.stack([X.ravel(), Y.ravel(), Z.ravel()], 1)
    keep = np.ones(len(pts), bool)
    seen = np.zeros(len(pts), np.int32)
    for mask, pose in images:
        h, w = mask.shape
        pc = pts @ pose.R_cam_from_world.T + pose.t_cam_from_world
        z = pc[:, 2]
        with np.errstate(divide="ignore", invalid="ignore"):
            u = K.f * pc[:, 0] / z + K.cx
            v = K.f * pc[:, 1] / z + K.cy
        inside = (z > 0) & (u >= 0) & (u < w) & (v >= 0) & (v < h)
        ui, vi = u[inside].astype(int), v[inside].astype(int)
        fg = np.zeros(len(pts), bool)
        fg[np.where(inside)[0]] = mask[vi, ui] > 0
        keep &= ~inside | fg          # carve only where this camera can actually see
        seen += inside
    occ = keep & (seen >= max(3, int(0.4 * len(images))))
    return pts[occ], voxel


def visible_top(images: list[tuple[np.ndarray, Pose]], K: Intrinsics, reach: float) -> float:
    """Highest z (m) that every camera still sees at horizontal distance `reach`."""
    rings: dict[int, list] = {}
    for mask, pose in images:
        d = pose.R_world_from_cam @ np.array([0.0, (0 - K.cy) / K.f, 1.0])
        elev = math.atan2(d[2], math.hypot(d[0], d[1]))
        horiz = max(0.0, math.hypot(pose.center[0], pose.center[1]) - reach)
        rings.setdefault(round(pose.polar_deg / 5), []).append(pose.center[2] + horiz * math.tan(elev))
    # each ring must see the whole way round; the best ring sets the limit
    return max(min(t) for t in rings.values())


def leg_from_hull(pts: np.ndarray, voxel: float, cfg: Config, z_top: float | None = None) -> LegModel | None:
    if z_top is not None:
        pts = pts[pts[:, 2] < z_top]
    if len(pts) < 50:
        return None
    zs = np.unique(np.round(pts[:, 2] / voxel).astype(int))[::-1]       # top -> bottom
    slices = []
    for zi in zs:
        sl = pts[np.round(pts[:, 2] / voxel).astype(int) == zi]
        slices.append((zi * voxel, len(sl), sl[:, :2].mean(0), sl))
    raw = np.array([s[1] for s in slices], float)
    areas = np.array([np.median(raw[max(0, i - 1):i + 2]) for i in range(len(raw))])
    # The top few slices are leg; find where the area jumps (ankle -> foot).
    top = max(3, len(slices) // 10)
    leg_area = np.median(areas[:top])
    ankle_idx = None
    for i in range(top, len(slices)):
        if areas[i] > 1.8 * leg_area:
            ankle_idx = i
            break
        leg_area = np.median(areas[max(0, i - top):i + 1])
    if ankle_idx is None or ankle_idx < 3:
        return None
    leg = slices[:ankle_idx]
    zc = np.array([s[0] for s in leg])
    cxy = np.array([s[2] for s in leg])
    # line fit x(z), y(z)
    A = np.column_stack([zc, np.ones_like(zc)])
    (mx, bx), *_ = np.linalg.lstsq(A, cxy[:, 0], rcond=None)
    (my, by), *_ = np.linalg.lstsq(A, cxy[:, 1], rcond=None)
    axis = np.array([mx, my, 1.0]); axis /= np.linalg.norm(axis)
    z_ankle = zc.min()
    ankle = np.array([mx * z_ankle + bx, my * z_ankle + by, z_ankle])
    radial = []
    for z, _, _, sl in leg:
        c = np.array([mx * z + bx, my * z + by])
        radial.append(np.linalg.norm(sl[:, :2] - c, axis=1))
    radius = float(np.percentile(np.concatenate(radial), 98)) + voxel
    span = zc.max() - zc.min()
    if span < 0.08:
        # Too little of the leg is visible to trust its tilt (short arm radius): keep the
        # configured axis direction and only take the leg's position and size.
        d = np.asarray(cfg.safety.default_leg_axis, float); d /= np.linalg.norm(d)
        c = np.array([cxy[:, 0].mean(), cxy[:, 1].mean()])
        radial = [np.linalg.norm(sl[:, :2] - c, axis=1) for _, _, _, sl in leg]
        radius = float(np.percentile(np.concatenate(radial), 98)) + voxel
        axis, ankle = d, np.array([c[0], c[1], z_ankle])
        source = "analyze (axis assumed)"
    else:
        source = "analyze"
    if math.degrees(math.acos(min(1.0, axis[2]))) > 45:
        log.warning("leg axis tilted >45 deg, rejecting")
        return None
    # never protect less than the configured default leg
    radius = max(radius, cfg.safety.default_leg_radius_mm / 1000.0)
    return LegModel(ankle, axis, radius, source)


def analyze_leg(photos: list[tuple[Path, Pose]], cfg: Config, voxel_mm: float = 4.0) -> tuple[LegModel, dict]:
    """photos: discovery photos with their arm poses. Returns (leg model, diagnostics)."""
    diag = {"photos": len(photos)}
    if len(photos) < 4:
        diag["error"] = "need at least 4 discovery photos"
        return LegModel.default(cfg), diag
    K = guess_intrinsics(photos[0][0], cfg)
    masks = []
    for path, pose in photos:
        img = _read(path)
        if img is None:
            continue
        scale = 1.0
        if max(img.shape[:2]) > 1200:              # carving does not need full res
            scale = 1200 / max(img.shape[:2])
            img = cv2.resize(img, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        masks.append((silhouette(img), pose, scale))
    if not masks:
        diag["error"] = "no readable photos"
        return LegModel.default(cfg), diag
    s = masks[0][2]
    Ks = Intrinsics(K.f * s, K.cx * s, K.cy * s)
    half = 0.8 * cfg.arm.radius_mm / 1000.0
    ims = [(m, p) for m, p, _ in masks]
    pts, vox = carve(ims, Ks, half, voxel_mm / 1000.0)
    diag["hull_voxels"] = int(len(pts))
    # Only trust heights every camera can see, measured a little in front of the axis.
    z_top = visible_top(ims, Ks, reach=0.1) - 2 * vox
    diag["visible_top_mm"] = round(z_top * 1000, 1)
    leg = leg_from_hull(pts, vox, cfg, z_top)
    if leg is None:
        diag["error"] = "could not isolate the leg; using the default (conservative) model"
        return LegModel.default(cfg), diag
    diag["fg_fraction"] = round(float(np.mean([m.mean() / 255 for m, _, _ in masks])), 3)
    return leg, diag
