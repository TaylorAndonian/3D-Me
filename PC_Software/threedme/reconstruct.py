"""reconstruct.py — foot photogrammetry on top of COLMAP (via pycolmap) and OpenMVS.

Version 2 (Oct 2026). The photos decide the geometry; the arm only gives hints.

What changed from v1 and why
----------------------------
v1 trusted the arm: it matched features over the whole photo (room included), solved
the cameras, then pulled them onto the arm positions within 3 mm. A real foot is never
perfectly still, and the room is rigid with the arm, so SfM followed the room and the
foot smeared. The fixes copy what the established tools do:

1. **Mask the background** (turntable workflow of Meshroom / 3DF Zephyr / Artec /
   RealityScan, see masks.py). Features come from the foot only, so every camera is
   solved *relative to the foot*. Any rigid movement of the foot (it drifting,
   rotating at the hip) is absorbed: to the software it is the same as the camera
   being somewhere slightly different.

2. **Photos first, arm as a soft prior** (COLMAP pose_prior_mapper / OpenMVG GPS
   priors approach). Structure-from-motion runs on the photos alone. The arm
   positions are then used only to
     - choose which photos to match (neighbouring viewpoints + the previous few shots),
     - put pieces of the model that SfM could not connect into one frame,
     - give metric scale (the arm radius is in millimetres),
     - a weak position prior in bundle adjustment (default sigma 20 mm, robust Cauchy
       loss), so a photo whose arm position is wrong, or a foot that moved, cannot
       drag the model.

3. **Robust to the foot bending** (non-rigid motion at the ankle). Bundle adjustment
   uses a Cauchy loss on reprojection error, points that do not fit across photos are
   removed, and photos that still do not fit (foot moved *and* changed shape) are
   dropped from the model instead of bending it.

4. **Foot-motion report.** After solving, the camera positions found from the photos
   are compared with the arm positions. The difference over the scan is how much the
   foot moved (result.json -> foot_motion_mm, and motion.json per photo).

Main entry point: run_pipeline().
"""
from __future__ import annotations

import json
import logging
import math
import shutil
import subprocess
import time
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Callable

import numpy as np
import pycolmap

from .config import Config
from .kinematics import Pose
from . import masks as masking

log = logging.getLogger("threedme.reconstruct")
Progress = Callable[[str, float], None]

IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".JPG", ".JPEG", ".PNG"}


@dataclass
class PipelineResult:
    mode: str
    workspace: str
    num_images: int
    num_registered: int = 0
    num_points: int = 0
    mean_reproj_error_px: float = float("nan")
    mean_track_length: float = float("nan")
    masked: bool = False
    sfm_models: list = field(default_factory=list)       # sizes of the pieces SfM found
    from_prior_only: int = 0                               # photos placed by the arm alone
    dropped_images: list = field(default_factory=list)    # photos that did not fit the foot
    pose_shift_mm: dict = field(default_factory=dict)     # photo-solved vs arm camera positions
    foot_motion_mm: dict = field(default_factory=dict)    # same, after removing a global offset
    scale_correction: float = 1.0                         # from consecutive-photo steps
    suggested_camera_roll_deg: float | None = None
    mount_tilt_deg: float | None = None
    sparse_ply: str | None = None
    model_glb: str | None = None
    dense_mesh: str | None = None
    warnings: list = field(default_factory=list)
    seconds: float = 0.0

    def to_dict(self):
        d = dict(self.__dict__)
        for k, v in d.items():
            if isinstance(v, float) and math.isnan(v):
                d[k] = None
        return d


# --------------------------------------------------------------------------- helpers
def _device(cfg: Config):
    return pycolmap.Device.cuda if cfg.reconstruction.use_gpu else pycolmap.Device.cpu


def _list_images(image_dir: Path) -> list[str]:
    return sorted(p.name for p in image_dir.iterdir() if p.suffix in IMAGE_EXTS)


def _rot(img) -> np.ndarray:
    cfw = img.cam_from_world() if callable(img.cam_from_world) else img.cam_from_world
    return cfw.rotation.matrix()


def _pose_of(img) -> Pose:
    """Pose object (same type as the arm's) for a solved COLMAP image."""
    R_cw = _rot(img)
    return Pose(0.0, 0.0, np.asarray(img.projection_center(), float), R_cw.T)


def _extract(db: Path, image_dir: Path, names: list[str], cfg: Config, mask_dir: Path | None):
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = cfg.camera.model
    if cfg.camera.params:
        reader.camera_params = cfg.camera.params
    if mask_dir is not None:
        reader.mask_path = str(mask_dir)
    ext = pycolmap.FeatureExtractionOptions()
    if cfg.camera.max_image_size:
        ext.max_image_size = cfg.camera.max_image_size
    ext.use_gpu = cfg.reconstruction.use_gpu
    # Skin and fabric are low-contrast: lower peak threshold = more features. With the
    # background masked off, 8000 per photo is plenty and keeps matching fast.
    ext.sift.max_num_features = 8000
    ext.sift.peak_threshold = 0.004
    pycolmap.extract_features(db, image_dir, image_names=names,
                              camera_mode=pycolmap.CameraMode.SINGLE,
                              reader_options=reader, extraction_options=ext,
                              device=_device(cfg))


def _match_options(cfg: Config):
    m = pycolmap.FeatureMatchingOptions()
    m.use_gpu = cfg.reconstruction.use_gpu
    m.guided_matching = False          # ~2 GB RAM per thread on 12 MP photos (crashed v1)
    return m


def _pairs(names: list[str], poses: dict[str, Pose], cfg: Config) -> list[tuple[str, str]]:
    """Which photos to match: viewpoints within pair_max_angle_deg of each other (from
    the arm), plus each photo with the next few taken (capture order = file order).
    The sequential pairs do not depend on the arm at all, and photos taken seconds
    apart see the foot in nearly the same position."""
    pairs = set()
    win = max(1, int(cfg.reconstruction.sequential_overlap))
    for i in range(len(names)):
        for j in range(i + 1, min(len(names), i + 1 + win)):
            pairs.add((names[i], names[j]))
    posed = [n for n in names if n in poses]
    if len(posed) > 2:
        dirs = np.array([poses[n].view_dir for n in posed])
        cos_lim = math.cos(math.radians(cfg.reconstruction.pair_max_angle_deg))
        for i in range(len(posed)):
            for j in range(i + 1, len(posed)):
                if dirs[i] @ dirs[j] >= cos_lim:
                    pairs.add((posed[i], posed[j]))
    return sorted(pairs)


def _match(db: Path, work: Path, names: list[str], poses: dict[str, Pose], cfg: Config):
    if not poses and len(names) <= 250:
        log.info("matching all pairs (no arm poses)")
        pycolmap.match_exhaustive(db, matching_options=_match_options(cfg), device=_device(cfg))
        return
    pairs = _pairs(names, poses, cfg)
    lst = work / "pairs.txt"
    lst.write_text("\n".join(f"{a} {b}" for a, b in pairs) + "\n")
    po = pycolmap.ImportedPairingOptions()
    po.match_list_path = str(lst)
    log.info("matching %d pairs (neighbouring viewpoints + sequential)", len(pairs))
    pycolmap.match_image_pairs(db, matching_options=_match_options(cfg), pairing_options=po,
                               device=_device(cfg))


def _write_pose_priors(db_path: Path, poses: dict[str, Pose], sigma_m: float):
    """Store arm positions as COLMAP pose priors (with their uncertainty) so the CLI
    tools (colmap pose_prior_mapper) can use them too."""
    db = pycolmap.Database.open(str(db_path))
    try:
        if db.num_pose_priors():
            return
        for img in db.read_all_images():
            p = poses.get(img.name)
            if p is None:
                continue
            prior = pycolmap.PosePrior()
            prior.position = p.center
            prior.position_covariance = np.eye(3) * sigma_m ** 2
            prior.coordinate_system = pycolmap.PosePriorCoordinateSystem.CARTESIAN
            prior.corr_data_id = img.data_id
            db.write_pose_prior(prior)
    finally:
        db.close()


def _apply_roll(poses: dict[str, Pose], delta_deg: float) -> dict[str, Pose]:
    """Rotate every camera about its own viewing axis (phone mounted rotated)."""
    r = math.radians(delta_deg)
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return {n: replace(p, R_world_from_cam=p.R_world_from_cam @ Rz) for n, p in poses.items()}


def _adopt_intrinsics(db_path: Path, rec: pycolmap.Reconstruction):
    """Copy the camera intrinsics SfM estimated into the database."""
    cam = max(rec.cameras.values(),
              key=lambda c: sum(1 for i in rec.images.values() if i.camera_id == c.camera_id))
    db = pycolmap.Database.open(str(db_path))
    try:
        for c in db.read_all_cameras():
            if c.model == cam.model and c.width == cam.width and c.height == cam.height:
                c.params = cam.params
                db.update_camera(c)
    finally:
        db.close()


def _posed_reconstruction(db_path: Path, poses: dict[str, Pose]) -> pycolmap.Reconstruction:
    """A reconstruction whose images are registered at the given poses (no points yet)."""
    db = pycolmap.Database.open(str(db_path))
    rec = pycolmap.Reconstruction()
    try:
        for cam in db.read_all_cameras():
            rec.add_camera(cam)
        for rig in db.read_all_rigs():
            rec.add_rig(rig)
        images = {img.image_id: img for img in db.read_all_images()}
        frames = db.read_all_frames()
        for fr in frames:
            rec.add_frame(fr)
        for img in images.values():
            rec.add_image(img)
        for fr in frames:
            img_ids = [d.id for d in fr.data_ids]
            name = images[img_ids[0]].name if img_ids else None
            p = poses.get(name)
            if p is None:
                continue
            rot = pycolmap.Rotation3d(p.R_cam_from_world)
            rec.frame(fr.frame_id).rig_from_world = pycolmap.Rigid3d(rot, p.t_cam_from_world)
            rec.register_frame(fr.frame_id)
    finally:
        db.close()
    return rec


def _sim3_lsq(src: np.ndarray, dst: np.ndarray):
    """Umeyama similarity dst ~ s R src + t. Returns (s, R, t)."""
    ms, md = src.mean(0), dst.mean(0)
    A, B = src - ms, dst - md
    U, D, Vt = np.linalg.svd(B.T @ A / len(src))
    E = np.eye(3)
    E[2, 2] = np.sign(np.linalg.det(U @ Vt))
    R = U @ E @ Vt
    s = np.trace(np.diag(D) @ E) / max((A ** 2).sum(1).mean(), 1e-15)
    return s, R, md - s * R @ ms


def _motion_report(rec: pycolmap.Reconstruction, poses: dict[str, Pose], out: Path,
                   res: PipelineResult):
    """Compare photo-solved camera positions with the arm positions.

    pose_shift  = raw difference (arm model error + foot movement).
    foot_motion = difference after removing the best overall rigid offset, i.e. how far
                  the foot wandered during the scan relative to where it started.
    """
    imgs = sorted((i for i in rec.images.values() if i.has_pose and i.name in poses),
                  key=lambda i: i.name)
    if len(imgs) < 4:
        return
    S = np.array([i.projection_center() for i in imgs])
    A = np.array([poses[i.name].center for i in imgs])
    raw = np.linalg.norm(S - A, axis=1) * 1000
    s, R, t = _sim3_lsq(A, S)
    fit = (s * (R @ A.T)).T + t
    mot = np.linalg.norm(S - fit, axis=1) * 1000
    res.pose_shift_mm = {"mean": round(float(raw.mean()), 1), "max": round(float(raw.max()), 1)}
    res.foot_motion_mm = {"mean": round(float(mot.mean()), 1), "p90": round(float(np.percentile(mot, 90)), 1),
                          "max": round(float(mot.max()), 1)}
    (out / "motion.json").write_text(json.dumps(
        {"note": "per photo, capture order: mm between where the photos say the camera was "
                 "(relative to the foot) and where the arm says it was",
         "photos": [{"name": i.name, "pose_shift_mm": round(float(r), 1), "foot_motion_mm": round(float(m), 1)}
                    for i, r, m in zip(imgs, raw, mot)]}, indent=1))
    if mot.max() > 15:
        res.warnings.append(
            f"The foot moved up to {mot.max():.0f} mm during the scan (typical {np.median(mot):.0f} mm). "
            "The model follows the foot, not the arm, so this is handled; resting the calf on a "
            "support and a faster scan will still sharpen the result.")


def _rescale_from_steps(rec: pycolmap.Reconstruction, poses: dict[str, Pose], res: PipelineResult,
                        min_step_m: float = 0.02) -> float:
    """Fix the model's scale using how far the camera moved between *consecutive* photos.

    Fitting the whole model to the arm positions at once gives a scale that is biased when
    the foot moves (a foot that turned 3 deg during the scan made it 3 % too small in tests).
    Between two photos taken seconds apart the foot barely moves, so the ratio of
    photo-solved to arm step lengths is an unbiased scale measurement (the same idea as
    scaling visual odometry with wheel odometry). The median over all steps is used."""
    imgs = sorted((i for i in rec.images.values() if i.has_pose and i.name in poses), key=lambda i: i.name)
    ratios = []
    for a, b in zip(imgs, imgs[1:]):
        da = np.linalg.norm(poses[b.name].center - poses[a.name].center)
        if da < min_step_m:
            continue
        ds = np.linalg.norm(b.projection_center() - a.projection_center())
        ratios.append(ds / da)
    if len(ratios) < 8:
        return 1.0
    r = float(np.median(ratios))
    if not 0.8 < r < 1.25:
        res.warnings.append(f"Scale check from consecutive photos disagrees by {abs(r - 1) * 100:.0f} %: kept the "
                            "arm-fitted scale. Check arm.radius_mm.")
        return 1.0
    if abs(r - 1) > 0.003:
        C = np.mean([i.projection_center() for i in imgs], axis=0)
        s = 1.0 / r
        rec.transform(pycolmap.Sim3d(s, pycolmap.Rotation3d(np.eye(3)), (1 - s) * C))
    return r


def _bundle_adjust(rec: pycolmap.Reconstruction, poses: dict[str, Pose] | None, cfg: Config,
                   refine_intrinsics: bool = True):
    """Robust bundle adjustment. With poses: arm positions are a weak prior
    (sigma = reconstruction.pose_prior_sigma_mm, Cauchy loss so outliers cannot pull)."""
    opts = pycolmap.BundleAdjustmentOptions()
    opts.refine_focal_length = refine_intrinsics
    opts.refine_extra_params = refine_intrinsics
    opts.refine_principal_point = False
    opts.ceres.loss_function_type = pycolmap.LossFunctionType.CAUCHY
    opts.ceres.loss_function_scale = 1.0                  # px
    conf = pycolmap.BundleAdjustmentConfig()
    for iid in rec.reg_image_ids():
        conf.add_image(iid)
    priors = []
    if poses:
        sigma = cfg.reconstruction.pose_prior_sigma_mm / 1000.0
        for img in rec.images.values():
            p = poses.get(img.name)
            if p is None or not img.has_pose:
                continue
            pr = pycolmap.PosePrior()
            pr.position = p.center
            pr.position_covariance = np.eye(3) * sigma ** 2
            pr.coordinate_system = pycolmap.PosePriorCoordinateSystem.CARTESIAN
            pr.corr_data_id = img.data_id
            priors.append(pr)
    if len(priors) >= 3:
        prior_opts = pycolmap.PosePriorBundleAdjustmentOptions()
        prior_opts.ceres.prior_position_loss_function_type = pycolmap.LossFunctionType.CAUCHY
        prior_opts.prior_position_fallback_stddev = sigma
        prior_opts.alignment_ransac.max_error = 3 * sigma
        ba = pycolmap.create_pose_prior_bundle_adjuster(opts, prior_opts, conf, priors, rec)
    else:
        # No metric anchor: fix one camera so the gauge is defined.
        ids = list(rec.reg_image_ids())
        if ids:
            conf.set_constant_rig_from_world_pose(rec.image(ids[0]).frame_id)
        ba = pycolmap.create_default_bundle_adjuster(opts, conf, rec)
    ba.solve()


def _mount_check(rec: pycolmap.Reconstruction, poses: dict[str, Pose], cfg: Config, res: PipelineResult):
    """Compare solved camera orientations with the arm model. A consistent rotation
    about the lens axis means arm.camera_roll_deg is wrong (phone mounted rotated)."""
    deltas = []
    for img in rec.images.values():
        p = poses.get(img.name)
        if p is None or not img.has_pose:
            continue
        deltas.append(_rot(img) @ p.R_cam_from_world.T)
    if len(deltas) < 5:
        return
    U, _, Vt = np.linalg.svd(np.mean(deltas, axis=0))
    R = U @ Vt
    theta = math.degrees(math.atan2(R[1, 0], R[0, 0]))
    tilt = math.degrees(math.acos(max(-1.0, min(1.0, R[2, 2]))))
    roll = (cfg.arm.camera_roll_deg - theta + 180) % 360 - 180
    res.suggested_camera_roll_deg = round(roll, 1)
    res.mount_tilt_deg = round(tilt, 1)
    if abs(theta) > 5:
        res.warnings.append(f"Phone appears rotated {-theta:.0f} deg in its mount: set arm.camera_roll_deg "
                            f"to {roll:.0f} in config.yaml (leg detection uses it).")
    if tilt > 5:
        res.warnings.append(f"Phone is tilted {tilt:.0f} deg away from the scan centre.")


def _filter_points(rec: pycolmap.Reconstruction, max_err_px: float = 2.0, radius_m: float | None = None):
    for pid in list(rec.point3D_ids()):
        pt = rec.point3D(pid)
        if pt.error > max_err_px or pt.track.length() < 3 or (
                radius_m and np.linalg.norm(pt.xyz) > radius_m):
            rec.delete_point3D(pid)


def _remove_isolated(rec: pycolmap.Reconstruction, k: int = 8, z: float = 3.0):
    """Statistical outlier removal: drop points far from their neighbours."""
    ids = list(rec.point3D_ids())
    if len(ids) < k * 4:
        return
    from scipy.spatial import cKDTree
    xyz = np.array([rec.point3D(i).xyz for i in ids])
    dist, _ = cKDTree(xyz).query(xyz, k + 1)
    m = dist[:, 1:].mean(1)
    cut = np.median(m) + z * 1.4826 * np.median(np.abs(m - np.median(m)))
    for i, d in zip(ids, m):
        if d > cut:
            rec.delete_point3D(i)


def _image_errors(rec: pycolmap.Reconstruction) -> dict[int, tuple[float, int]]:
    """Mean reprojection error and number of 3D points seen, per registered image."""
    out = {}
    for iid in rec.reg_image_ids():
        img = rec.image(iid)
        errs = []
        for p2 in img.points2D:
            if p2.has_point3D():
                errs.append(rec.point3D(p2.point3D_id).error)
        out[iid] = (float(np.mean(errs)) if errs else float("inf"), len(errs))
    return out


def _drop_misfits(rec: pycolmap.Reconstruction, res: PipelineResult, max_err_px: float = 3.0,
                  min_points: int = 15) -> int:
    """Remove photos that do not agree with the rest (the foot moved and changed shape
    while they were taken, or a bad mask). They are left out rather than bending the model."""
    dropped = 0
    for iid, (err, n) in _image_errors(rec).items():
        if err > max_err_px or n < min_points:
            img = rec.image(iid)
            res.dropped_images.append(img.name)
            rec.deregister_frame(img.frame_id)
            dropped += 1
    return dropped


def _export_points(rec: pycolmap.Reconstruction, out: Path) -> tuple[str, str | None]:
    ply = out / "sparse_points.ply"
    rec.export_PLY(str(ply))
    glb = None
    try:
        import trimesh
        xyz = np.array([p.xyz for p in rec.points3D.values()])
        rgb = np.array([p.color for p in rec.points3D.values()], dtype=np.uint8)
        if len(xyz):
            cloud = trimesh.PointCloud(xyz, colors=np.column_stack([rgb, np.full(len(rgb), 255, np.uint8)]))
            glb = out / "model_points.glb"
            trimesh.Scene(cloud).export(str(glb))
    except Exception as exc:  # pragma: no cover - optional
        log.warning("GLB point export failed: %s", exc)
    return str(ply), (str(glb) if glb else None)


def _pick_axis_signs(rec: pycolmap.Reconstruction, poses: dict[str, Pose], cfg: Config,
                     res: PipelineResult) -> dict[str, Pose]:
    """Check the arm's axis directions against the photos. If the base or arm turns the
    other way than the model assumes (firmware az.invert / pol.invert), the camera
    positions come out mirrored. Try all four sign combinations against the SfM
    cameras and use the one that fits; tell the user which setting to flip."""
    from .kinematics import pose_from_joints
    imgs = [i for i in rec.images.values() if i.has_pose and i.name in poses]
    if len(imgs) < 6:
        return poses
    S = np.array([i.projection_center() for i in imgs])
    Zs = np.array([_rot(i)[2] for i in imgs])
    spread = float(np.sqrt(((S - S.mean(0)) ** 2).sum(1).mean())) or 1.0

    def variant(flip1, flip2):
        out = {}
        for n, p in poses.items():
            j1 = -p.j1_deg if flip1 else p.j1_deg
            j2 = 360.0 - p.j2_deg if flip2 else p.j2_deg      # mirror about the zero pose (j2 = 180)
            out[n] = pose_from_joints(j1, j2, cfg.arm)
        return out

    def cost(vp):
        A = np.array([vp[i.name].center for i in imgs])
        Z = np.array([vp[i.name].R_cam_from_world[2] for i in imgs])
        s, R, t = _sim3_lsq(A, S)
        c = float(np.sqrt((np.linalg.norm((s * (R @ A.T)).T + t - S, axis=1) ** 2).mean())) / spread
        d = float(np.sqrt((np.linalg.norm((R @ Z.T).T - Zs, axis=1) ** 2).mean()))
        return c + d

    options = [("as configured", False, False), ("base reversed", True, False),
               ("arm reversed", False, True), ("base and arm reversed", True, True)]
    scored = []
    for name, f1, f2 in options:
        vp = poses if not (f1 or f2) else variant(f1, f2)
        scored.append((cost(vp), name, f1, f2, vp))
    scored.sort(key=lambda t: t[0])
    base_cost = next(t[0] for t in scored if t[1] == "as configured")
    # Near-ties happen (a mirrored arm plus a 180 deg phone roll looks almost the same):
    # among options within 10 % of the best, take the one that changes the least.
    close = [t for t in scored if t[0] <= 1.1 * scored[0][0]]
    best = min(close, key=lambda t: (int(t[2]) + int(t[3]), t[0]))
    log.info("axis-sign check: %s", ", ".join(f"{t[1]}={t[0]:.3f}" for t in scored))
    if best[1] != "as configured" and best[0] < 0.6 * base_cost:
        fix = (["az.invert"] if best[2] else []) + (["pol.invert"] if best[3] else [])
        res.warnings.append(f"The photos fit the arm better with the {best[1]}. Used that for this scan; "
                            f"flip {' and '.join(fix)} on the arm (SET <key> 0/1) so the directions match.")
        return best[4]
    return poses


# --------------------------------------------------------------------------- SfM core
def _sfm_models(db: Path, image_dir: Path, sparse: Path) -> list[pycolmap.Reconstruction]:
    """Plain incremental SfM from the photos alone. May return several pieces."""
    opts = pycolmap.IncrementalPipelineOptions()
    opts.multiple_models = True
    opts.min_model_size = 6
    opts.extract_colors = False
    recs = pycolmap.incremental_mapping(db, image_dir, sparse, opts)
    return sorted(recs.values(), key=lambda r: -r.num_reg_images())


def _align_piece(rec: pycolmap.Reconstruction, poses: dict[str, Pose], tol_m: float) -> bool:
    """Bring one SfM piece into the arm's (metric) frame, robustly."""
    reg = [i for i in rec.images.values() if i.has_pose and i.name in poses]
    if len(reg) < 4:
        return False
    ransac = pycolmap.RANSACOptions()
    ransac.max_error = tol_m
    sim = pycolmap.align_reconstruction_to_locations(
        rec, [i.name for i in reg], np.array([poses[i.name].center for i in reg]), 3, ransac)
    if sim is None:
        return False
    rec.transform(sim)
    return True


def _guided(db: Path, image_dir: Path, sparse: Path, names: list[str], poses: dict[str, Pose],
            cfg: Config, res: PipelineResult, progress: Progress) -> tuple[pycolmap.Reconstruction | None, dict]:
    """Photos first; arm positions used to stitch pieces, scale the model and as a soft prior."""
    pieces = _sfm_models(db, image_dir, sparse)
    res.sfm_models = [p.num_reg_images() for p in pieces]
    log.info("SfM pieces: %s", res.sfm_models)
    if not pieces:
        res.warnings.append("The photos alone could not be connected; placed them with the arm positions "
                            "only. Expect a rough model: check focus, light and the masks.")
        _write_pose_priors(db, poses, cfg.reconstruction.pose_prior_sigma_mm / 1000)
        rec = _posed_reconstruction(db, poses)
        res.from_prior_only = len(poses)
        return rec, poses

    big = pieces[0]
    poses = _pick_axis_signs(big, poses, cfg, res)
    tol = cfg.reconstruction.prior_align_tolerance_mm / 1000.0
    if not _align_piece(big, poses, tol):
        if big.num_reg_images() >= 0.8 * len(names):
            res.warnings.append("Could not match the photo model to the arm positions: scale is arbitrary.")
            return big, {}
        tol *= 3
        if not _align_piece(big, poses, tol):
            res.warnings.append("Arm positions disagree with the photos; delivered the largest photo-only piece "
                                "(arbitrary scale).")
            return big, {}
    _mount_check(big, poses, cfg, res)
    if res.suggested_camera_roll_deg is not None and \
            abs((res.suggested_camera_roll_deg - cfg.arm.camera_roll_deg + 180) % 360 - 180) > 5:
        poses = _apply_roll(poses, res.suggested_camera_roll_deg - cfg.arm.camera_roll_deg)
        res.warnings.append(f"Used the measured phone roll ({res.suggested_camera_roll_deg:.0f} deg) for this scan.")

    # Where each photo is: from the largest piece that solved it, else from the arm.
    _adopt_intrinsics(db, big)
    start: dict[str, Pose] = {}
    for piece in pieces:
        if piece is not big and not _align_piece(piece, poses, tol):
            continue
        for img in piece.images.values():
            if img.has_pose and img.name not in start:
                start[img.name] = _pose_of(img)
    n_solved = len(start)
    for n, p in poses.items():
        start.setdefault(n, p)
    res.from_prior_only = len(start) - n_solved
    if res.from_prior_only:
        res.warnings.append(f"{res.from_prior_only} photos could not be placed from the photos alone; "
                            "started them at the arm position and let bundle adjustment move them.")

    progress("bundle adjustment", 0.6)
    _write_pose_priors(db, poses, cfg.reconstruction.pose_prior_sigma_mm / 1000)
    rec = _posed_reconstruction(db, start)
    rec = pycolmap.triangulate_points(rec, db, image_dir, sparse, clear_points=True)
    for _ in range(2):
        _bundle_adjust(rec, poses, cfg)
        _filter_points(rec, max_err_px=4.0)
        rec = pycolmap.triangulate_points(rec, db, image_dir, sparse, clear_points=False)
    _bundle_adjust(rec, poses, cfg)
    return rec, poses


# --------------------------------------------------------------------------- OpenMVS
OPENMVS_TOOLS = ["InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "RefineMesh", "TextureMesh"]


def _openmvs_dirs(cfg: Config) -> list[Path]:
    dirs = []
    if cfg.reconstruction.openmvs_bin_dir:
        dirs.append(Path(cfg.reconstruction.openmvs_bin_dir))
    tools_root = Path(__file__).resolve().parent.parent / "tools" / "openmvs"
    if tools_root.exists():
        dirs += sorted({p.parent for p in tools_root.rglob("InterfaceCOLMAP*")})
    return dirs


def find_openmvs(cfg: Config) -> dict[str, str] | None:
    found = {}
    dirs = _openmvs_dirs(cfg)
    for tool in OPENMVS_TOOLS:
        cand = None
        for d in dirs:
            for ext in ("", ".exe"):
                p = d / f"{tool}{ext}"
                if p.exists() and not cand:
                    cand = str(p.resolve())
        cand = cand or shutil.which(tool)
        if not cand:
            return None
        found[tool] = cand
    return found


def _run(cmd: list[str], cwd: Path):
    log.info("$ %s", " ".join(cmd))
    r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise RuntimeError(f"{Path(cmd[0]).name} failed:\n{r.stdout[-2000:]}\n{r.stderr[-2000:]}")


def _undistorted_masks(rec_dir: Path, mask_dir: Path, names: list[str], mvs: Path) -> Path | None:
    """OpenMVS works on undistorted photos, so the masks must be undistorted the same way.
    Trick: give COLMAP's undistorter the (widened) masks as if they were the photos."""
    import cv2
    src = mvs.parent / "mask_src"
    if src.exists():
        shutil.rmtree(src)
    masking.dilate_masks(mask_dir, names, src)
    tmp = mvs.parent / "mask_undist"
    if tmp.exists():
        shutil.rmtree(tmp)
    pycolmap.undistort_images(str(tmp), str(rec_dir), str(src))
    out = mvs / "masks"
    out.mkdir(exist_ok=True)
    n = 0
    for f in (tmp / "images").iterdir():
        m = cv2.imread(str(f), cv2.IMREAD_GRAYSCALE)
        if m is None:
            continue
        m = np.where(m > 127, 255, 0).astype(np.uint8)
        stem = Path(f.name).stem
        cv2.imwrite(str(out / f"{stem}.mask.png"), m)
        n += 1
    shutil.rmtree(tmp, ignore_errors=True)
    shutil.rmtree(src, ignore_errors=True)
    return out if n else None


def _dense_mesh(rec_dir: Path, image_dir: Path, out: Path, tools: dict[str, str], progress: Progress,
                mask_dir: Path | None = None, names: list[str] | None = None) -> str:
    mvs = out / "mvs"
    if mvs.exists():
        shutil.rmtree(mvs)
    progress("undistorting", 0.72)
    pycolmap.undistort_images(str(mvs), str(rec_dir), str(image_dir))
    # OpenMVS reads the classic COLMAP text format; COLMAP 4 binaries add rigs/frames it
    # does not know, so hand it text files only.
    sp = mvs / "sparse"
    pycolmap.Reconstruction(str(sp)).write_text(str(sp))
    for f in list(sp.glob("*.bin")) + [sp / "rigs.txt", sp / "frames.txt"]:
        if f.exists():
            f.unlink()
    mdir = None
    if mask_dir is not None and names:
        try:
            mdir = _undistorted_masks(rec_dir, mask_dir, names, mvs)
        except Exception as exc:
            log.warning("could not prepare masks for OpenMVS: %s", exc)
    progress("densifying", 0.76)
    _run([tools["InterfaceCOLMAP"], "-i", ".", "-o", "scene.mvs", "--image-folder", "images"], mvs)
    dens = [tools["DensifyPointCloud"], "scene.mvs", "--resolution-level", "1", "--roi-border", "60"]
    if mdir is not None:
        try:   # depth only where the foot is: no room geometry glued to the foot
            _run(dens + ["--mask-path", "masks", "--ignore-mask-label", "0"], mvs)
        except RuntimeError as exc:
            log.warning("masked densify failed (%s); retrying without masks", str(exc)[:200])
            _run(dens, mvs)
    else:
        _run(dens, mvs)
    progress("meshing", 0.86)
    _run([tools["ReconstructMesh"], "scene_dense.mvs", "-p", "scene_dense.ply"], mvs)
    mesh = "scene_dense_mesh.ply"
    try:                                   # optional polish; it can fail on big/partial scans
        _run([tools["RefineMesh"], "scene_dense.mvs", "-m", "scene_dense_mesh.ply",
              "-o", "scene_dense_mesh_refine.mvs", "--scales", "1"], mvs)
        if (mvs / "scene_dense_mesh_refine.ply").exists():
            mesh = "scene_dense_mesh_refine.ply"
    except RuntimeError as exc:
        log.warning("RefineMesh failed, texturing the unrefined mesh: %s", str(exc)[:300])
    progress("texturing", 0.93)
    _run([tools["TextureMesh"], "scene_dense.mvs", "-m", mesh,
          "-o", "model.mvs", "--export-type", "glb"], mvs)
    glb = next(mvs.glob("model*.glb"), None)
    if not glb:
        raise RuntimeError("TextureMesh produced no GLB")
    final = out / "model.glb"
    # TextureMesh writes the texture as a separate PNG; re-pack with the texture embedded.
    try:
        import trimesh
        trimesh.load(str(glb)).export(str(final))
    except Exception as exc:
        log.warning("could not embed the texture (%s); copying GLB + PNG", exc)
        shutil.copy(glb, final)
        for png in mvs.glob("model*.png"):
            shutil.copy(png, out / png.name)
    return str(final)


# --------------------------------------------------------------------------- main
def run_pipeline(image_dir: str | Path, out_dir: str | Path, cfg: Config,
                 poses: dict[str, Pose] | None = None, mode: str = "auto",
                 dense: bool = True, progress: Progress | None = None,
                 mask_dir: str | Path | None = None) -> PipelineResult:
    """Reconstruct a scan.

    image_dir — folder of photos (file order = capture order).
    poses     — {image filename: Pose} from the arm. None for hand-shot sets.
    mode      — "guided" (photos first, arm as soft prior; default when poses exist),
                "photos" (ignore the arm entirely, arbitrary scale) or "auto".
                Old names: hybrid/posed -> guided, unposed -> photos.
    dense     — run OpenMVS if available.
    mask_dir  — ready-made COLMAP masks; otherwise they are computed (reconstruction.masking).
    """
    t0 = time.time()
    progress = progress or (lambda stage, frac: None)
    image_dir, out = Path(image_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = _list_images(image_dir)
    if len(names) < 3:
        raise ValueError(f"Need at least 3 photos, found {len(names)}")
    poses = {k: v for k, v in (poses or {}).items() if k in names}
    mode = {"hybrid": "guided", "posed": "guided", "unposed": "photos"}.get(mode, mode)
    if mode == "auto":
        mode = "guided" if len(poses) >= 0.5 * len(names) else "photos"
    if mode == "guided" and not poses:
        raise ValueError("mode 'guided' needs arm poses")
    if mode == "photos":
        poses_for_match = poses           # still fine for choosing pairs
        poses = {}
    else:
        poses_for_match = poses
    res = PipelineResult(mode=mode, workspace=str(out), num_images=len(names))

    # 1. masks
    mdir = Path(mask_dir) if mask_dir else None
    if mdir is None and cfg.reconstruction.masking:
        if masking.available():
            progress("masking the foot", 0.02)
            mdir = out / "masks"
            try:
                cover = masking.make_masks(image_dir, names, mdir,
                                           progress=lambda f: progress("masking the foot", 0.02 + 0.13 * f))
                low = [n for n, c in cover.items() if c < 0.03]
                if len(low) > 0.2 * len(names):
                    res.warnings.append(f"The foot was hard to find in {len(low)} photos (masks nearly empty).")
            except Exception as exc:
                log.exception("masking failed")
                res.warnings.append(f"Masking failed ({exc}); used whole photos, so the room may confuse the model.")
                mdir = None
        else:
            res.warnings.append("Background masking is off: install rembg (pip install rembg[cpu]) so the room "
                                "is ignored. Without it a moving foot smears.")
    res.masked = mdir is not None

    # 2. features + matches
    db = out / "database.db"
    for f in out.glob("database.db*"):
        f.unlink()
    progress("extracting features", 0.15)
    _extract(db, image_dir, names, cfg, mdir)
    progress("matching", 0.3)
    _match(db, out, names, poses_for_match, cfg)

    # 3. geometry
    sparse = out / "sparse"
    if sparse.exists():
        shutil.rmtree(sparse)
    sparse.mkdir()
    progress("solving geometry", 0.45)
    if mode == "guided":
        rec, poses = _guided(db, image_dir, sparse, names, poses, cfg, res, progress)
    else:
        pieces = _sfm_models(db, image_dir, sparse)
        res.sfm_models = [p.num_reg_images() for p in pieces]
        rec = pieces[0] if pieces else None
        if rec is not None:
            _bundle_adjust(rec, None, cfg)
            res.warnings.append("No arm poses used: model scale is arbitrary.")
    if rec is None or rec.num_reg_images() < 3:
        raise RuntimeError("Structure-from-motion failed: the photos could not be connected. "
                           "Check focus, light and that the foot has texture (marker dots help).")

    # 4. clean up: drop photos that do not fit the foot, then points that do not fit
    if _drop_misfits(rec, res):
        rec = pycolmap.triangulate_points(rec, db, image_dir, sparse, clear_points=False)
        _bundle_adjust(rec, poses or None, cfg)
    if res.dropped_images:
        res.warnings.append(f"Left out {len(res.dropped_images)} photos that did not fit the rest "
                            "(foot moved or changed shape while they were taken).")
    radius = None
    if poses:
        radius = float(np.mean([np.linalg.norm(p.center) for p in poses.values()]))
        r = _rescale_from_steps(rec, poses, res)
        res.scale_correction = round(1.0 / r, 4)
        _motion_report(rec, poses, out, res)
    _filter_points(rec, radius_m=radius)
    _remove_isolated(rec)
    rec.extract_colors_for_all_images(str(image_dir))
    final = sparse / "final"
    final.mkdir(exist_ok=True)
    rec.write(str(final))

    res.num_registered = rec.num_reg_images()
    res.num_points = rec.num_points3D()
    res.mean_reproj_error_px = round(rec.compute_mean_reprojection_error(), 3)
    res.mean_track_length = round(rec.compute_mean_track_length(), 2)
    progress("exporting", 0.68)
    res.sparse_ply, res.model_glb = _export_points(rec, out)

    if dense:
        tools = find_openmvs(cfg)
        if tools:
            try:
                res.dense_mesh = _dense_mesh(final, image_dir, out, tools, progress, mdir, names)
                res.model_glb = res.dense_mesh
            except Exception as exc:
                res.warnings.append(f"Dense meshing failed, delivering point cloud: {exc}")
        else:
            res.warnings.append("OpenMVS not found: delivered sparse point cloud only.")

    res.seconds = round(time.time() - t0, 1)
    (out / "result.json").write_text(json.dumps(res.to_dict(), indent=2))
    progress("done", 1.0)
    return res


def poses_from_json(path: str | Path, cfg: Config) -> dict[str, Pose]:
    """Load {filename: {j1_deg, j2_deg} or {azimuth_deg, polar_deg}} (as saved by the server)."""
    from .kinematics import pose_from_joints, pose_from_sphere
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    return {name: (pose_from_joints(v["j1_deg"], v["j2_deg"], cfg.arm) if "j1_deg" in v
                   else pose_from_sphere(v["azimuth_deg"], v["polar_deg"], cfg.arm))
            for name, v in data.items()}


if __name__ == "__main__":  # CLI: python -m threedme.reconstruct IMAGES OUT [--poses poses.json]
    import argparse
    from .config import load_config
    ap = argparse.ArgumentParser(description="3D-Me reconstruction")
    ap.add_argument("images"); ap.add_argument("out")
    ap.add_argument("--poses", help="JSON {filename: {j1_deg, j2_deg}} (session poses.json)")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--mode", default="auto", choices=["auto", "guided", "photos", "hybrid", "posed", "unposed"])
    ap.add_argument("--masks", help="folder of ready-made COLMAP masks (<photo>.png)")
    ap.add_argument("--no-dense", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    c = load_config(a.config)
    ps = poses_from_json(a.poses, c) if a.poses else None
    r = run_pipeline(a.images, a.out, c, ps, a.mode, dense=not a.no_dense, mask_dir=a.masks,
                     progress=lambda s, f: print(f"[{f * 100:5.1f}%] {s}", flush=True))
    print(json.dumps(r.to_dict(), indent=2))
