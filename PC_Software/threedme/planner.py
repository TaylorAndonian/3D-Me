"""Scan planning: Fibonacci-sphere waypoints, leg no-go zone, travel ordering."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math
import numpy as np

from .config import Config
from .kinematics import pose_from_sphere, motor_from_sphere, sphere_angles


@dataclass
class LegModel:
    """The lower leg as a half-infinite cylinder starting at the ankle (metres)."""
    ankle: np.ndarray
    axis: np.ndarray
    radius: float
    source: str = "default"

    @classmethod
    def default(cls, cfg: Config) -> "LegModel":
        s = cfg.safety
        ax = np.asarray(s.default_leg_axis, float)
        return cls(np.asarray(s.default_ankle_mm, float) / 1000.0, ax / np.linalg.norm(ax),
                   s.default_leg_radius_mm / 1000.0, "default")

    def clearance(self, p: np.ndarray) -> float:
        """Distance from point p to the leg surface (negative = inside). Points below
        the ankle plane are measured to the ankle disc edge, so the foot itself is
        not treated as leg."""
        v = np.asarray(p, float) - self.ankle
        s = float(v @ self.axis)
        radial = float(np.linalg.norm(v - s * self.axis))
        if s >= 0:
            return radial - self.radius
        # below the ankle: distance to the ankle cylinder's bottom rim/face
        if radial <= self.radius:
            return -s
        return math.hypot(radial - self.radius, s)

    def to_dict(self) -> dict:
        return {"ankle_mm": (self.ankle * 1000).round(1).tolist(),
                "axis": self.axis.round(4).tolist(),
                "radius_mm": round(self.radius * 1000, 1), "source": self.source}

    @classmethod
    def from_dict(cls, d: dict) -> "LegModel":
        ax = np.asarray(d["axis"], float)
        return cls(np.asarray(d["ankle_mm"], float) / 1000.0, ax / np.linalg.norm(ax),
                   d["radius_mm"] / 1000.0, d.get("source", "saved"))


@dataclass
class Waypoint:
    index: int
    azimuth_deg: float
    polar_deg: float
    motor_1_deg: float
    motor_2_deg: float
    command: str

    def to_dict(self):
        return asdict(self)


def fibonacci_sphere(n: int) -> np.ndarray:
    i = np.arange(n) + 0.5
    z = 1 - 2 * i / n
    r = np.sqrt(1 - z * z)
    theta = math.pi * (3 - math.sqrt(5)) * i
    return np.column_stack([r * np.cos(theta), r * np.sin(theta), z])


def _reachable(az: float, pol: float, cfg: Config) -> tuple[bool, float]:
    a, p = cfg.arm.azimuth, cfg.arm.polar
    if not (p.min_deg <= pol <= p.max_deg):
        return False, az
    for cand in (az, az + 360, az - 360):
        if a.min_deg <= cand <= a.max_deg:
            return True, cand
    return False, az


def _is_safe(az: float, pol: float, leg: LegModel, cfg: Config) -> bool:
    pose = pose_from_sphere(az, pol, cfg.arm)
    return leg.clearance(pose.center) >= cfg.safety.leg_clearance_mm / 1000.0


def _make_waypoints(angles: list[tuple[float, float]], cfg: Config) -> list[Waypoint]:
    out = []
    for k, (az, pol) in enumerate(angles):
        m1, m2 = motor_from_sphere(az, pol, cfg.arm)
        out.append(Waypoint(k, round(az, 3), round(pol, 3), round(m1, 3), round(m2, 3),
                            f"MOVE {m1:.2f} {m2:.2f}"))
    return out


def order_for_travel(angles: list[tuple[float, float]], band_deg: float = 15.0) -> list[tuple[float, float]]:
    """Serpentine through polar bands so neither axis makes long moves.
    Azimuth never wraps, which keeps the phone cable from winding up."""
    bands: dict[int, list] = {}
    for az, pol in angles:
        bands.setdefault(int(pol // band_deg), []).append((az, pol))
    ordered, forward = [], True
    for b in sorted(bands):
        row = sorted(bands[b], key=lambda t: t[0], reverse=not forward)
        ordered.extend(row)
        forward = not forward
    return ordered


def plan_scan(cfg: Config, leg: LegModel | None = None, quality: str = "standard",
              count: int | None = None) -> dict:
    leg = leg or LegModel.default(cfg)
    n = count or cfg.scan.presets.get(quality)
    if not n:
        raise ValueError(f"Unknown quality '{quality}'. Choose from {list(cfg.scan.presets)}")
    kept, unreachable, unsafe = [], 0, 0
    for v in fibonacci_sphere(n):
        az, pol = sphere_angles(v)
        ok, az = _reachable(az, pol, cfg)
        if not ok:
            unreachable += 1
            continue
        if not _is_safe(az, pol, leg, cfg):
            unsafe += 1
            continue
        kept.append((az, pol))
    wps = _make_waypoints(order_for_travel(kept), cfg)
    return {"quality": quality, "sphere_points": n, "waypoints": [w.to_dict() for w in wps],
            "count": len(wps), "skipped_unreachable": unreachable, "skipped_no_go": unsafe,
            "leg": leg.to_dict()}


def discovery_waypoints(cfg: Config, leg: LegModel | None = None) -> list[dict]:
    """A short ring of photos at a polar angle known to be clear of the leg."""
    leg = leg or LegModel.default(cfg)
    n = cfg.scan.discovery_count
    rings = cfg.scan.discovery_polar_deg
    rings = rings if isinstance(rings, (list, tuple)) else [rings]
    a = cfg.arm.azimuth
    span = min(a.max_deg - a.min_deg, 360.0)
    step = span / n if span >= 360 else span / max(n - 1, 1)
    angles = []
    for r, pol in enumerate(rings):
        row = [a.min_deg + k * step for k in range(n)]
        if r % 2:
            row.reverse()                                   # serpentine between rings
        for az in row:
            if _is_safe(az, pol, leg, cfg) and _reachable(az, pol, cfg)[0]:
                angles.append((az, pol))
    return [w.to_dict() for w in _make_waypoints(angles, cfg)]
