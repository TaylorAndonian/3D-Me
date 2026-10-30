"""Synthetic scan generator for testing without hardware.

Ray-casts an analytic 'foot' (ellipsoid) and 'leg' (cylinder) with a procedural
texture from the exact camera poses the planner produces. Ground truth geometry is
known, so reconstructions can be scored in millimetres.
"""
from __future__ import annotations

import math
from pathlib import Path
import numpy as np
import cv2

FOOT_C = np.array([0.02, 0.0, 0.0])
FOOT_R = np.array([0.12, 0.045, 0.05])
ANKLE = np.array([-0.05, 0.0, 0.02])
LEG_R = 0.045
LEG_TOP = 0.40


def intrinsics(w=800, h=600, f=720.0):
    return w, h, f, w / 2, h / 2


_rng = np.random.default_rng(3)
_DIRS = _rng.normal(size=(24, 3)); _DIRS /= np.linalg.norm(_DIRS, axis=1, keepdims=True)
_FREQ = _rng.uniform(120, 900, size=24)
_PHASE = _rng.uniform(0, 2 * math.pi, size=(24, 3))


def texture(p: np.ndarray) -> np.ndarray:
    arg = p @ (_DIRS * _FREQ[:, None]).T                      # (N,24)
    col = np.stack([np.sin(arg + _PHASE[:, c]).sum(1) for c in range(3)], 1)
    col = 0.5 + 0.5 * np.tanh(col / 2.5)
    return (col * 200 + 30).clip(0, 255)


def _ray_ellipsoid(o, d):
    oo, dd = (o - FOOT_C) / FOOT_R, d / FOOT_R
    a = (dd * dd).sum(1); b = 2 * (oo * dd).sum(1); c = (oo * oo).sum() - 1
    disc = b * b - 4 * a * c
    t = np.where(disc > 0, (-b - np.sqrt(np.maximum(disc, 0))) / (2 * a), np.inf)
    return np.where(t > 0, t, np.inf)


def _ray_leg(o, d):
    oo = o - ANKLE
    a = d[:, 0] ** 2 + d[:, 1] ** 2
    b = 2 * (oo[0] * d[:, 0] + oo[1] * d[:, 1])
    c = oo[0] ** 2 + oo[1] ** 2 - LEG_R ** 2
    disc = b * b - 4 * a * c
    t = np.where(disc > 0, (-b - np.sqrt(np.maximum(disc, 0))) / (2 * a + 1e-12), np.inf)
    z = oo[2] + t * d[:, 2]
    ok = (t > 0) & (z >= 0) & (z <= LEG_TOP - ANKLE[2])
    return np.where(ok, t, np.inf)


def render(pose, w=800, h=600, f=720.0, motion=None, clutter=False, return_mask=False):
    """Render one photo.

    motion  — (R, t): the foot+leg moved rigidly, world = R @ body + t (simulates a foot
              that is not held still). Texture moves with the foot.
    clutter — textured "room" (sphere, radius 1.2 m) fixed in the world, like a real
              cluttered background that stays put while the foot moves.
    """
    u, v = np.meshgrid(np.arange(w) + 0.5, np.arange(h) + 0.5)
    rays_cam = np.stack([(u - w / 2) / f, (v - h / 2) / f, np.ones_like(u)], -1).reshape(-1, 3)
    d = rays_cam @ pose.R_world_from_cam.T
    d /= np.linalg.norm(d, axis=1, keepdims=True)
    o = pose.center
    if motion is not None:
        Rm, tm = motion
        ob, db = Rm.T @ (o - tm), d @ Rm            # ray in the foot's own frame
    else:
        ob, db = o, d
    t = np.minimum(_ray_ellipsoid(ob, db), _ray_leg(ob, db))
    hit = np.isfinite(t)
    img = np.empty((d.shape[0], 3))
    img[:] = (70, 70, 75)                                     # plain backdrop
    if clutter:
        # ray / sphere |o + s d| = 1.2 (camera is inside): far root
        b = d @ o
        sroom = -b + np.sqrt(np.maximum(b * b - (o @ o - 1.2 ** 2), 0))
        q = o + d * sroom[:, None]
        img[:] = texture(q * 1.5)
    p = ob + db[hit] * t[hit, None]
    shade = 0.55 + 0.45 * np.clip(-(db[hit] @ np.array([0.3, 0.2, -0.9])), 0, 1)
    img[hit] = texture(p) * shade[:, None]
    out = img.reshape(h, w, 3).astype(np.uint8)
    if return_mask:
        return out, hit.reshape(h, w)
    return out


def surface_distance(points: np.ndarray) -> np.ndarray:
    """Approximate distance (m) from points to the nearest synthetic surface."""
    q = (points - FOOT_C) / FOOT_R
    k = np.linalg.norm(q, axis=1)
    d_foot = np.abs(k - 1) * (np.linalg.norm(points - FOOT_C, axis=1) / np.maximum(k, 1e-9))
    rel = points - ANKLE
    radial = np.hypot(rel[:, 0], rel[:, 1])
    d_leg = np.where((rel[:, 2] >= 0) & (rel[:, 2] <= LEG_TOP), np.abs(radial - LEG_R), np.inf)
    return np.minimum(d_foot, d_leg)


def write_scan(poses, out_dir: Path, w=800, h=600, f=720.0, prefix="wp"):
    out_dir.mkdir(parents=True, exist_ok=True)
    names = []
    for k, pose in enumerate(poses):
        name = f"{prefix}_{k:03d}.jpg"
        cv2.imwrite(str(out_dir / name), cv2.cvtColor(render(pose, w, h, f), cv2.COLOR_RGB2BGR),
                    [cv2.IMWRITE_JPEG_QUALITY, 93])
        names.append(name)
    return names


def truth_points(n=60000) -> np.ndarray:
    """Dense samples of the true foot + leg surface (world, metres)."""
    rng = np.random.default_rng(1)
    u = rng.normal(size=(n, 3)); u /= np.linalg.norm(u, axis=1, keepdims=True)
    foot = FOOT_C + u * FOOT_R
    th = rng.uniform(0, 2 * math.pi, n); z = rng.uniform(0, LEG_TOP - ANKLE[2], n)
    leg = ANKLE + np.column_stack([LEG_R * np.cos(th), LEG_R * np.sin(th), z])
    leg = leg[surface_distance(leg) < 1e-6]
    # keep only surface that is not inside the other shape
    q = (leg - FOOT_C) / FOOT_R
    leg = leg[np.linalg.norm(q, axis=1) >= 1]
    rel = foot - ANKLE
    inside_leg = (np.hypot(rel[:, 0], rel[:, 1]) < LEG_R) & (rel[:, 2] > 0)
    return np.vstack([foot[~inside_leg], leg])


def icp_to_truth(points: np.ndarray, iters: int = 30) -> np.ndarray:
    """Rigidly move reconstructed points onto the true surface (scale kept)."""
    from scipy.spatial import cKDTree
    T = truth_points(); tree = cKDTree(T)
    P = points.copy()
    for _ in range(iters):
        d, idx = tree.query(P)
        keep = d < np.percentile(d, 80)
        A, B = P[keep], T[idx[keep]]
        ma, mb = A.mean(0), B.mean(0)
        U, _, Vt = np.linalg.svd((B - mb).T @ (A - ma))
        E = np.eye(3); E[2, 2] = np.sign(np.linalg.det(U @ Vt))
        R = U @ E @ Vt
        P = (R @ (P - ma).T).T + mb
    return P
