"""reconstruct.py — pose-seeded photogrammetry on top of COLMAP (via pycolmap).

Three modes:
  * hybrid  — (default when arm poses exist) self-calibrating SfM restricted to
              neighbouring viewpoints, then aligned and pulled onto the arm poses.
              Best when the phone's intrinsics are not calibrated.
  * posed   — the arm told us where every photo was taken. Features are matched only
              between neighbouring viewpoints, points are triangulated from the known
              poses, then bundle adjustment refines intrinsics and nudges poses within
              a few millimetres. The result is in real-world metres from the start.
  * unposed — classic structure-from-motion for hand-shot test sets. If any arm poses
              are known it is aligned to them afterwards (gives metric scale).

Dense reconstruction, meshing and texturing are handed to OpenMVS when its binaries
are available; otherwise the pipeline still delivers a coloured sparse point cloud
(PLY + GLB) so the phone always has something to show.

Main entry point: run_pipeline().
"""
from __future__ import annotations

import json
import logging
import math
import os
import shutil
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import numpy as np
import pycolmap

from .config import Config
from .kinematics import Pose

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
    pose_shift_mm: dict = field(default_factory=dict)
    # How the phone is actually rotated in its mount, measured from the photos.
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


def _extract(db: Path, image_dir: Path, names: list[str], cfg: Config):
    reader = pycolmap.ImageReaderOptions()
    reader.camera_model = cfg.camera.model
    if cfg.camera.params:
        reader.camera_params = cfg.camera.params
    ext = pycolmap.FeatureExtractionOptions()
    if cfg.camera.max_image_size:
        ext.max_image_size = cfg.camera.max_image_size
    ext.use_gpu = cfg.reconstruction.use_gpu
    # Skin is low-contrast: more, smaller features help.
    ext.sift.max_num_features = 12000
    ext.sift.peak_threshold = 0.004
    pycolmap.extract_features(db, image_dir, image_names=names,
                              camera_mode=pycolmap.CameraMode.SINGLE,
                              reader_options=reader, extraction_options=ext,
                              device=_device(cfg))


def _match_options(cfg: Config):
    m = pycolmap.FeatureMatchingOptions()
    m.use_gpu = cfg.reconstruction.use_gpu
    # Guided matching needs ~2 GB of RAM per CPU thread on 12 MP phone photos, which
    # crashed the server on a real scan (out of memory). The arm poses already
    # restrict matching to nearby views, so plain matching + geometric verification
    # is enough and ~5x faster.
    m.guided_matching = False
    return m


def _neighbour_pairs(poses: dict[str, Pose], max_angle_deg: float) -> list[tuple[str, str]]:
    names = sorted(poses)
    dirs = np.array([poses[n].view_dir for n in names])
    cos_lim = math.cos(math.radians(max_angle_deg))
    pairs = []
    for i in range(len(names)):
        for j in range(i + 1, len(names)):
            if dirs[i] @ dirs[j] >= cos_lim:
                pairs.append((names[i], names[j]))
    return pairs


def _match(db: Path, work: Path, poses: dict[str, Pose] | None, cfg: Config):
    if poses and len(poses) > 2:
        pairs = _neighbour_pairs(poses, cfg.reconstruction.pair_max_angle_deg)
        lst = work / "pairs.txt"
        lst.write_text("\n".join(f"{a} {b}" for a, b in pairs) + "\n")
        po = pycolmap.ImportedPairingOptions()
        po.match_list_path = str(lst)
        log.info("matching %d pose-guided pairs", len(pairs))
        pycolmap.match_image_pairs(db, matching_options=_match_options(cfg), pairing_options=po,
                                   device=_device(cfg))
    else:
        pycolmap.match_exhaustive(db, matching_options=_match_options(cfg), device=_device(cfg))


def _write_pose_priors(db_path: Path, poses: dict[str, Pose]):
    """Store arm positions as COLMAP pose priors so the CLI tools can use them too."""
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
            prior.coordinate_system = pycolmap.PosePriorCoordinateSystem.CARTESIAN
            prior.corr_data_id = img.data_id
            db.write_pose_prior(prior)
    finally:
        db.close()


def _apply_roll(poses: dict[str, Pose], delta_deg: float) -> dict[str, Pose]:
    """Rotate every camera about its own viewing axis (phone mounted rotated)."""
    from dataclasses import replace
    r = math.radians(delta_deg)
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return {n: replace(p, R_world_from_cam=p.R_world_from_cam @ Rz) for n, p in poses.items()}


def _adopt_intrinsics(db_path: Path, rec: pycolmap.Reconstruction):
    """Copy the camera intrinsics SfM estimated into the database."""
    cam = max(rec.cameras.values(), key=lambda c: sum(1 for i in rec.images.values() if i.camera_id == c.camera_id))
    db = pycolmap.Database.open(str(db_path))
    try:
        for c in db.read_all_cameras():
            if c.model == cam.model and c.width == cam.width and c.height == cam.height:
                c.params = cam.params
                db.update_camera(c)
    finally:
        db.close()


def _posed_reconstruction(db_path: Path, poses: dict[str, Pose]) -> pycolmap.Reconstruction:
    """Build a reconstruction whose images are already registered at the arm poses."""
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


def _pose_shift(rec: pycolmap.Reconstruction, poses: dict[str, Pose]) -> dict:
    shifts = []
    for img in rec.images.values():
        if img.has_pose and img.name in poses:
            shifts.append(np.linalg.norm(img.projection_center() - poses[img.name].center) * 1000)
    if not shifts:
        return {}
    s = np.array(shifts)
    return {"mean": round(float(s.mean()), 2), "max": round(float(s.max()), 2)}


def _refine(rec: pycolmap.Reconstruction, poses: dict[str, Pose], cfg: Config, refine_poses: bool):
    opts = pycolmap.BundleAdjustmentOptions()
    opts.refine_focal_length = True
    opts.refine_extra_params = True
    opts.refine_principal_point = False
    opts.refine_rig_from_world = refine_poses
    conf = pycolmap.BundleAdjustmentConfig()
    for iid in rec.reg_image_ids():
        conf.add_image(iid)
    if refine_poses:
        priors = []
        for img in rec.images.values():
            p = poses.get(img.name)
            if p is None or not img.has_pose:
                continue
            pr = pycolmap.PosePrior()
            pr.position = p.center
            sigma = cfg.reconstruction.pose_prior_sigma_mm / 1000.0
            pr.position_covariance = np.eye(3) * sigma ** 2
            pr.coordinate_system = pycolmap.PosePriorCoordinateSystem.CARTESIAN
            pr.corr_data_id = img.data_id
            priors.append(pr)
        prior_opts = pycolmap.PosePriorBundleAdjustmentOptions()
        ba = pycolmap.create_pose_prior_bundle_adjuster(opts, prior_opts, conf, priors, rec)
    else:
        for iid in rec.reg_image_ids():
            conf.set_constant_rig_from_world_pose(rec.image(iid).frame_id)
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
        R_sfm = img.cam_from_world().rotation.matrix() if callable(img.cam_from_world) \
            else img.cam_from_world.rotation.matrix()
        deltas.append(R_sfm @ p.R_cam_from_world.T)
    if len(deltas) < 5:
        return
    M = np.mean(deltas, axis=0)
    U, _, Vt = np.linalg.svd(M)
    R = U @ Vt                                         # mean rotation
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
    Zs = np.array([i.cam_from_world.rotation.matrix()[2] if not callable(i.cam_from_world)
                   else i.cam_from_world().rotation.matrix()[2] for i in imgs])
    spread = float(np.sqrt(((S - S.mean(0)) ** 2).sum(1).mean())) or 1.0

    def variant(name, flip1, flip2):
        out = {}
        for n, p in poses.items():
            j1 = -p.j1_deg if flip1 else p.j1_deg
            j2 = 360.0 - p.j2_deg if flip2 else p.j2_deg      # mirror about the zero pose (j2 = 180)
            out[n] = pose_from_joints(j1, j2, cfg.arm)
        return out

    def cost(vp):
        A = np.array([vp[i.name].center for i in imgs])
        Z = np.array([vp[i.name].R_cam_from_world[2] for i in imgs])
        ma, ms = A.mean(0), S.mean(0)
        U, D, Vt = np.linalg.svd((S - ms).T @ (A - ma) / len(A))
        E = np.eye(3); E[2, 2] = np.sign(np.linalg.det(U @ Vt))
        R = U @ E @ Vt
        s = np.trace(np.diag(D) @ E) / max((A - ma).var(0).sum(), 1e-12)
        c = float(np.sqrt((np.linalg.norm((s * (R @ (A - ma).T)).T + ms - S, axis=1) ** 2).mean())) / spread
        d = float(np.sqrt((np.linalg.norm((R @ Z.T).T - Zs, axis=1) ** 2).mean()))
        return c + d

    options = [("as configured", False, False), ("base reversed", True, False),
               ("arm reversed", False, True), ("base and arm reversed", True, True)]
    scored = []
    for name, f1, f2 in options:
        vp = poses if not (f1 or f2) else variant(name, f1, f2)
        scored.append((cost(vp), name, f1, f2, vp))
    scored.sort(key=lambda t: t[0])
    base_cost = next(t[0] for t in scored if t[1] == "as configured")
    best = scored[0]
    log.info("axis-sign check: %s", ", ".join(f"{t[1]}={t[0]:.3f}" for t in scored))
    if best[1] != "as configured" and best[0] < 0.6 * base_cost:
        fix = []
        if best[2]:
            fix.append("az.invert")
        if best[3]:
            fix.append("pol.invert")
        res.warnings.append(f"The photos fit the arm better with the {best[1]}. Used that for this scan; "
                            f"flip {' and '.join(fix)} on the arm (SET <key> 0/1) so the directions match.")
        return best[4]
    return poses


def _sfm(db: Path, image_dir: Path, sparse: Path, poses: dict[str, Pose],
         cfg: Config, res: PipelineResult) -> pycolmap.Reconstruction | None:
    """Self-calibrating incremental SfM, then snapped onto the arm's coordinate frame.

    Phone intrinsics are rarely known exactly; letting SfM estimate them and then
    aligning to the arm positions was ~8x more accurate in synthetic tests than
    triangulating from fixed poses with a guessed focal length."""
    recs = pycolmap.incremental_mapping(db, image_dir, sparse)
    if not recs:
        return None
    rec = max(recs.values(), key=lambda r: r.num_reg_images())
    if not poses:
        res.warnings.append("No arm poses: model scale is arbitrary.")
        return rec
    poses.update(_pick_axis_signs(rec, poses, cfg, res))
    reg = [i for i in rec.images.values() if i.has_pose and i.name in poses]
    sim = None
    if len(reg) >= 3:
        ransac = pycolmap.RANSACOptions()
        ransac.max_error = 0.01                                  # 10 mm
        sim = pycolmap.align_reconstruction_to_locations(
            rec, [i.name for i in reg], np.array([poses[i.name].center for i in reg]), 3, ransac)
    if sim is None:
        res.warnings.append("Could not align to arm poses; model scale is arbitrary.")
        return rec
    rec.transform(sim)
    _refine(rec, poses, cfg, refine_poses=True)                  # pull gently toward arm poses
    return rec


# --------------------------------------------------------------------------- OpenMVS
OPENMVS_TOOLS = ["InterfaceCOLMAP", "DensifyPointCloud", "ReconstructMesh", "RefineMesh", "TextureMesh"]


def _openmvs_dirs(cfg: Config) -> list[Path]:
    dirs = []
    if cfg.reconstruction.openmvs_bin_dir:
        dirs.append(Path(cfg.reconstruction.openmvs_bin_dir))
    # Unzipped release in PC_Software/tools/openmvs (any sub-folder, e.g. vc17/x64/Release)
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
                    cand = str(p.resolve())          # absolute: the tools run inside the work folder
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


def _dense_mesh(rec_dir: Path, image_dir: Path, out: Path, tools: dict[str, str], progress: Progress) -> str:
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
    progress("densifying", 0.76)
    _run([tools["InterfaceCOLMAP"], "-i", ".", "-o", "scene.mvs", "--image-folder", "images"], mvs)
    # OpenMVS guesses a region of interest from the sparse points (+10 %) and cuts
    # everything outside it. The sparse points mostly sit on the middle of the foot, so
    # the toe and heel got sliced off flat. Keep a generous border instead.
    _run([tools["DensifyPointCloud"], "scene.mvs", "--resolution-level", "1",
          "--roi-border", "60"], mvs)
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
    # TextureMesh writes the texture as a separate PNG next to the GLB; a lone GLB then shows
    # up untextured. Re-pack it with the texture embedded so the file is self-contained.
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
                 dense: bool = True, progress: Progress | None = None) -> PipelineResult:
    """Reconstruct a scan.

    image_dir — folder of photos.
    poses     — {image filename: Pose} from the arm. None for hand-shot sets.
    mode      — "hybrid", "posed", "unposed" or "auto" (hybrid when most photos have poses).
    dense     — run OpenMVS if available.
    """
    t0 = time.time()
    progress = progress or (lambda stage, frac: None)
    image_dir, out = Path(image_dir), Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    names = _list_images(image_dir)
    if len(names) < 3:
        raise ValueError(f"Need at least 3 photos, found {len(names)}")
    poses = {k: v for k, v in (poses or {}).items() if k in names}
    if mode == "auto":
        mode = "hybrid" if len(poses) >= 0.8 * len(names) else "unposed"
    if mode in ("posed", "hybrid") and not poses:
        raise ValueError(f"mode '{mode}' needs arm poses")
    res = PipelineResult(mode=mode, workspace=str(out), num_images=len(names))

    db = out / "database.db"
    if db.exists():
        db.unlink()
    progress("extracting features", 0.05)
    _extract(db, image_dir, names, cfg)
    if poses:
        _write_pose_priors(db, poses)
    progress("matching", 0.25)
    _match(db, out, poses if mode in ("posed", "hybrid") else None, cfg)

    sparse = out / "sparse"
    sparse.mkdir(exist_ok=True)
    progress("solving geometry", 0.45)
    rec = None
    sfm_rec = None
    poses_trusted = bool(poses)
    if mode in ("hybrid", "unposed"):
        rec = _sfm(db, image_dir, sparse, poses, cfg, res)
        if mode == "hybrid" and (rec is None or rec.num_reg_images() < 0.9 * len(names)):
            # SfM split the scan into pieces (common when the top and the sole share few
            # features). Keep what it learned about the lens, then build the model from
            # the arm poses with those calibrated intrinsics.
            if rec is not None and rec.num_reg_images() >= 10:
                sfm_rec = pycolmap.Reconstruction(rec)          # fallback if the arm poses disagree
                _adopt_intrinsics(db, rec)
                _mount_check(rec, poses, cfg, res)      # the partial model is already aligned
                if res.suggested_camera_roll_deg is not None and \
                        abs((res.suggested_camera_roll_deg - cfg.arm.camera_roll_deg + 180) % 360 - 180) > 5:
                    poses = _apply_roll(poses, res.suggested_camera_roll_deg - cfg.arm.camera_roll_deg)
                    res.warnings.append(f"Used the measured phone roll ({res.suggested_camera_roll_deg:.0f} deg) "
                                        "for this scan.")
                res.warnings.append(f"SfM covered {rec.num_reg_images()}/{len(names)} photos: used it to "
                                    "calibrate the lens, then built the model from the arm poses.")
            else:
                res.warnings.append("Self-calibrating SfM failed; using the arm poses with EXIF intrinsics.")
            mode = res.mode = "posed"
            rec = None
    if mode == "posed":
        rec = _posed_reconstruction(db, poses)
        rec = pycolmap.triangulate_points(rec, db, image_dir, sparse, refine_intrinsics=False)
        progress("bundle adjustment", 0.55)
        _refine(rec, poses, cfg, refine_poses=False)       # intrinsics from fixed poses
        _refine(rec, poses, cfg, refine_poses=True)        # then let poses settle
        rec = pycolmap.triangulate_points(rec, db, image_dir, sparse, clear_points=True)
        if sfm_rec is not None and rec.num_points3D() < max(300, 0.3 * sfm_rec.num_points3D()):
            # The photos do not fit the arm poses (wrong zero pose, axis direction or lens
            # position). Deliver what SfM found from the photos alone instead of nothing.
            res.warnings.append(
                f"The photos do not match the arm positions (arm-pose model: {rec.num_points3D()} points, "
                f"photos alone: {sfm_rec.num_points3D()}). Check the zero pose (phone plate straight ABOVE "
                "the arm joint, camera looking DOWN) and the axis directions. Delivered the photo-only model.")
            rec = sfm_rec
            mode = res.mode = "photos-only"
            poses_trusted = False
    if rec is None:
        raise RuntimeError("Structure-from-motion failed: no images could be registered. "
                           "Use a textured 3D object (flat targets have no parallax).")
    if poses_trusted:
        res.pose_shift_mm = _pose_shift(rec, poses)
        if mode == "hybrid":
            _mount_check(rec, poses, cfg, res)

    radius = None
    if poses_trusted:
        radius = float(np.mean([np.linalg.norm(p.center) for p in poses.values()]))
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
                res.dense_mesh = _dense_mesh(final, image_dir, out, tools, progress)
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
    ap.add_argument("--poses", help="JSON {filename: {azimuth_deg, polar_deg}}")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--mode", default="auto", choices=["auto", "hybrid", "posed", "unposed"])
    ap.add_argument("--no-dense", action="store_true")
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    c = load_config(a.config)
    ps = poses_from_json(a.poses, c) if a.poses else None
    r = run_pipeline(a.images, a.out, c, ps, a.mode, dense=not a.no_dense,
                     progress=lambda s, f: print(f"[{f * 100:5.1f}%] {s}", flush=True))
    print(json.dumps(r.to_dict(), indent=2))
