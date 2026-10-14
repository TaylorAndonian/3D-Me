"""Arm angles <-> camera poses.

World frame: origin at the scan centre, Z up, metres.
Sphere angles: azimuth (about Z, from +X toward +Y) and polar (from +Z).
The camera sits on the sphere and looks at the centre.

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
    azimuth_deg: float
    polar_deg: float
    center: np.ndarray          # camera centre in world, metres
    R_world_from_cam: np.ndarray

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


def pose_from_sphere(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> Pose:
    a, p = math.radians(azimuth_deg), math.radians(polar_deg)
    centre = np.asarray(arm.center_mm, float) / 1000.0
    radial = sphere_point(azimuth_deg, polar_deg)
    C = centre + radial * (arm.radius_mm / 1000.0)
    z = -radial                                            # look at the centre
    # "up" in the image = toward the top of the sphere (decreasing polar).
    up = np.array([-math.cos(p) * math.cos(a), -math.cos(p) * math.sin(a), math.sin(p)])
    y = -up
    x = np.cross(y, z)
    R = np.column_stack([x, y, z])
    if arm.camera_roll_deg:
        r = math.radians(arm.camera_roll_deg)
        Rz = np.array([[math.cos(r), -math.sin(r), 0], [math.sin(r), math.cos(r), 0], [0, 0, 1]])
        R = R @ Rz
    return Pose(azimuth_deg, polar_deg, C, R)


def pose_from_motor(m1_deg: float, m2_deg: float, arm: ArmConfig) -> Pose:
    az_m, pol_m = (m1_deg, m2_deg) if arm.move_order == "azimuth,polar" else (m2_deg, m1_deg)
    return pose_from_sphere(arm.azimuth.to_sphere(az_m), arm.polar.to_sphere(pol_m), arm)


def motor_from_sphere(azimuth_deg: float, polar_deg: float, arm: ArmConfig) -> tuple[float, float]:
    az, pol = arm.azimuth.to_motor(azimuth_deg), arm.polar.to_motor(polar_deg)
    return (az, pol) if arm.move_order == "azimuth,polar" else (pol, az)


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
