"""Arm joint angles <-> camera poses.

World frame: origin at the scan centre (where the two joint axes cross), Z up, metres.

"Sphere" angles describe a viewing direction from the centre: azimuth about Z from
+X toward +Y, polar from +Z (0 = looking down from above, 180 = from below).

pan_tilt arm (3D-Me 1.2):
  joint 1 (j1) rotates everything about Z.
  joint 2 (j2) axis is horizontal; at j1 = 0 it lies along world X and the arm hangs
  toward -X. j2 = 0 puts the phone plate straight above that axis; positive j2 swings
  it toward -Y. The lens sits at axial position a = camera_axial_mm along the axis and
  radius r = radius_mm from it, looking straight at the axis.

  At a = 0 this is exactly a sphere of radius r around the centre, with
  sphere azimuth = j1 - 90 and polar = j2 (for j2 >= 0).

Camera frame follows the COLMAP / OpenCV convention:
x right, y down, z forward (out of the lens). COLMAP stores cam_from_world,
i.e. X_cam = R @ X_world + t.
"""
from __future__ import annotations

from dataclasses import dataclass
import math
import numpy as np

from .config import ArmConfig


@dataclass
class Pose:
    azimuth_deg: float          # sphere azimuth of the viewing direction (approximate for a != 0)
    polar_deg: float            # sphere polar of the viewing direction
    center: np.ndarray          # camera centre in world, metres
    R_world_from_cam: np.ndarray
    j1_deg: float = 0.0
    j2_deg: float = 0.0

    @property
    def R_cam_from_world(self) -> np.ndarray:
        return self.R_world_from_cam.T

    @property
    def t_cam_from_world(self) -> np.ndarray:
        return -self.R_cam_from_world @ self.center

    @property
    def view_dir(self) -> np.ndarray:
        return self.R_world_from_cam[:, 2]

    def quat_wxyz(self) -> np.ndarray:
        return rot_to_quat_wxyz(self.R_cam_from_world)


def sphere_point(azimuth_deg: float, polar_deg: float) -> np.ndarray:
    a, p = math.radians(azimuth_deg), math.radians(polar_deg)
    return np.array([math.sin(p) * math.cos(a), math.sin(p) * math.sin(a), math.cos(p)])


def sphere_angles(v: np.ndarray) -> tuple[float, float]:
    v = np.asarray(v, float) / np.linalg.norm(v)
    polar = math.degrees(math.acos(max(-1.0, min(1.0, v[2]))))
    azimuth = math.degrees(math.atan2(v[1], v[0]))
    return azimuth, polar


def _rz(deg: float) -> np.ndarray:
    c, s = math.cos(math.radians(deg)), math.sin(math.radians(deg))
    return np.array([[c, -s, 0], [s, c, 0], [0, 0, 1.0]])


def _roll(R: np.ndarray, arm: ArmConfig) -> np.ndarray:
    if not arm.camera_roll_deg:
        return R
    r = math.radians(arm.camera_roll_deg)
    Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
    return R @ Rz


def _wrap(deg: float) -> float:
    return (deg + 180.0) % 360.0 - 180.0


# --------------------------------------------------------------------------- pan-tilt
def pose_from_joints(j1_deg: float, j2_deg: float, arm: ArmConfig) -> Pose:
    centre = np.asarray(arm.center_mm, float) / 1000.0
    if arm.kind == "sphere":
        az, pol = _wrap(j1_deg - 90.0), j2_deg
        if pol < 0:
            az, pol = _wrap(az + 180.0), -pol
        p = _sphere_pose(az, pol, arm)
        p.j1_deg, p.j2_deg = j1_deg, j2_deg
        return p
    r = arm.radius_mm / 1000.0
    a = arm.camera_axial_mm / 1000.0
    t = math.radians(j2_deg)
    Rb = _rz(j1_deg)
    radial = Rb @ np.array([0.0, -math.sin(t), math.cos(t)])          # axis -> lens, unit
    look_at = centre + Rb @ np.array([a, 0.0, 0.0])                     # point on joint-2 axis
    C = look_at + radial * r
    z = -radial
    # image "up" = direction the camera moves when j2 decreases (toward the top)
    up = Rb @ np.array([0.0, math.cos(t), math.sin(t)])
    y = -up
    x = np.cross(y, z)
    R = _roll(np.column_stack([x, y, z]), arm)
    az, pol = sphere_angles(C - centre)
    return Pose(az, pol, C, R, j1_deg, j2_deg)


def plate_points(j1_deg: float, j2_deg: float, arm: ArmConfig, n: int = 7) -> np.ndarray:
    """Points along the arm-2 phone plate (world, metres) for collision checks."""
    centre = np.asarray(arm.center_mm, float) / 1000.0
    if arm.kind == "sphere":
        return pose_from_joints(j1_deg, j2_deg, arm).center[None, :]
    t = math.radians(j2_deg)
    Rb = _rz(j1_deg)
    radial = Rb @ np.array([0.0, -math.sin(t), math.cos(t)])
    xs = np.linspace(arm.plate_axial_mm[0], arm.plate_axial_mm[1], n) / 1000.0
    return np.array([centre + Rb @ np.array([x, 0, 0]) + radial * arm.plate_radius_mm / 1000.0 for x in xs])


def joints_from_sphere(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> list[tuple[float, float]]:
    """Joint solutions (j1, j2) that view the centre from this direction.
    Two mirror solutions exist (tilt to either side); both are returned."""
    j1 = _wrap(azimuth_deg + 90.0)
    return [(j1, polar_deg), (_wrap(j1 + 180.0), -polar_deg)]


# --------------------------------------------------------------------------- sphere
def _sphere_pose(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> Pose:
    a, p = math.radians(azimuth_deg), math.radians(polar_deg)
    centre = np.asarray(arm.center_mm, float) / 1000.0
    radial = sphere_point(azimuth_deg, polar_deg)
    C = centre + radial * (arm.radius_mm / 1000.0)
    z = -radial
    up = np.array([-math.cos(p) * math.cos(a), -math.cos(p) * math.sin(a), math.sin(p)])
    y = -up
    x = np.cross(y, z)
    return Pose(azimuth_deg, polar_deg, C, _roll(np.column_stack([x, y, z]), arm))


# --------------------------------------------------------------------------- public API
def pose_from_sphere(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> Pose:
    """Pose that views the centre from a sphere direction (first joint solution)."""
    j1, j2 = joints_from_sphere(azimuth_deg, polar_deg, arm)[0]
    return pose_from_joints(j1, j2, arm)


def pose_from_motor(m1_deg: float, m2_deg: float, arm: ArmConfig) -> Pose:
    """Pose from the angles the firmware reports (MOVE/WAIT/POS units)."""
    a_m, p_m = (m1_deg, m2_deg) if arm.move_order == "azimuth,polar" else (m2_deg, m1_deg)
    return pose_from_joints(arm.azimuth.to_joint(a_m), arm.polar.to_joint(p_m), arm)


def motor_from_joints(j1_deg: float, j2_deg: float, arm: ArmConfig) -> tuple[float, float]:
    a, p = arm.azimuth.to_motor(j1_deg), arm.polar.to_motor(j2_deg)
    return (a, p) if arm.move_order == "azimuth,polar" else (p, a)


def motor_from_sphere(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> tuple[float, float]:
    j1, j2 = joints_from_sphere(azimuth_deg, polar_deg, arm)[0]
    return motor_from_joints(j1, j2, arm)


def rot_to_quat_wxyz(R: np.ndarray) -> np.ndarray:
    m = R
    tr = m[0, 0] + m[1, 1] + m[2, 2]
    if tr > 0:
        s = math.sqrt(tr + 1.0) * 2
        q = [0.25 * s, (m[2, 1] - m[1, 2]) / s, (m[0, 2] - m[2, 0]) / s, (m[1, 0] - m[0, 1]) / s]
    elif m[0, 0] > m[1, 1] and m[0, 0] > m[2, 2]:
        s = math.sqrt(1.0 + m[0, 0] - m[1, 1] - m[2, 2]) * 2
        q = [(m[2, 1] - m[1, 2]) / s, 0.25 * s, (m[0, 1] + m[1, 0]) / s, (m[0, 2] + m[2, 0]) / s]
    elif m[1, 1] > m[2, 2]:
        s = math.sqrt(1.0 + m[1, 1] - m[0, 0] - m[2, 2]) * 2
        q = [(m[0, 2] - m[2, 0]) / s, (m[0, 1] + m[1, 0]) / s, 0.25 * s, (m[1, 2] + m[2, 1]) / s]
    else:
        s = math.sqrt(1.0 + m[2, 2] - m[0, 0] - m[1, 1]) * 2
        q = [(m[1, 0] - m[0, 1]) / s, (m[0, 2] + m[2, 0]) / s, (m[1, 2] + m[2, 1]) / s, 0.25 * s]
    q = np.array(q)
    return q / np.linalg.norm(q)
