"""Scan planning: Fibonacci-sphere waypoints, leg no-go zone, travel ordering."""
from __future__ import annotations

from dataclasses import dataclass, asdict
import math
import numpy as np

from .config import Config
from .kinematics import (joints_from_sphere, motor_from_joints, plate_points, pose_from_motor,
                         pose_from_joints, sphere_angles)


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


def _solve(az: float, pol: float, cfg: Config) -> tuple[float, float] | None:
    """Joint angles (j1, j2) that view the centre from sphere direction (az, pol),
    within the joint limits. Tries both mirror solutions and +-360 on joint 1."""
    a, p = cfg.arm.azimuth, cfg.arm.polar
    for j1, j2 in joints_from_sphere(az, pol, cfg.arm):
        if not (p.min_deg <= j2 <= p.max_deg):
            continue
        for cand in (j1, j1 + 360, j1 - 360):
            if a.min_deg <= cand <= a.max_deg:
                return cand, j2
    return None


def _is_safe(j1: float, j2: float, leg: LegModel, cfg: Config) -> bool:
    """Lens and the whole phone plate must stay clear of the leg."""
    need = cfg.safety.leg_clearance_mm / 1000.0
    pose = pose_from_joints(j1, j2, cfg.arm)
    if leg.clearance(pose.center) < need:
        return False
    return all(leg.clearance(q) >= need for q in plate_points(j1, j2, cfg.arm))


def _make_waypoints(joints: list[tuple[float, float]], cfg: Config) -> list[Waypoint]:
    out = []
    for k, (j1, j2) in enumerate(joints):
        pose = pose_from_joints(j1, j2, cfg.arm)
        m1, m2 = motor_from_joints(j1, j2, cfg.arm)
        out.append(Waypoint(k, round(pose.azimuth_deg, 3), round(pose.polar_deg, 3), round(m1, 3), round(m2, 3),
                            f"MOVE {m1:.2f} {m2:.2f}"))
    return out


def order_for_travel(joints: list[tuple[float, float]], band_deg: float = 15.0) -> list[tuple[float, float]]:
    """Serpentine through bands of joint 2 so neither joint makes long moves.
    Joint 1 never wraps, which keeps the phone cable from winding up."""
    bands: dict[int, list] = {}
    for j1, j2 in joints:
        bands.setdefault(int(math.floor(j2 / band_deg)), []).append((j1, j2))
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
        sol = _solve(az, pol, cfg)
        if sol is None:
            unreachable += 1
            continue
        if not _is_safe(*sol, leg, cfg):
            unsafe += 1
            continue
        kept.append(sol)
    wps = _make_waypoints(order_for_travel(kept), cfg)
    return {"quality": quality, "sphere_points": n, "waypoints": [w.to_dict() for w in wps],
            "count": len(wps), "skipped_unreachable": unreachable, "skipped_no_go": unsafe,
            "leg": leg.to_dict()}


def discovery_waypoints(cfg: Config, leg: LegModel | None = None) -> list[dict]:
    """Short rings of photos at polar angles known to be clear of the leg."""
    leg = leg or LegModel.default(cfg)
    n = cfg.scan.discovery_count
    rings = cfg.scan.discovery_polar_deg
    rings = rings if isinstance(rings, (list, tuple)) else [rings]
    joints = []
    for r, pol in enumerate(rings):
        row = []
        for k in range(n):
            sol = _solve(-180.0 + (k + 0.5) * 360.0 / n, pol, cfg)
            if sol and _is_safe(*sol, leg, cfg):
                row.append(sol)
        row.sort(key=lambda t: t[0], reverse=bool(r % 2))   # serpentine between rings
        joints.extend(row)
    return [w.to_dict() for w in _make_waypoints(joints, cfg)]


# --------------------------------------------------------------------------- fixed ring pattern
def plan_rings(cfg: Config, quality: str = "standard") -> dict:
    """Taylor's fixed scan pattern, in firmware angles (base = motor 1, arm = motor 2).

    Zero (0, 0): arm straight down, camera under the sole looking up, toes toward the
    back of the arm. The arm angle goes 0 (under the sole) -> 90 (level, side view)
    -> 180 (above the toes, looking down).

      1. one photo of the sole at (0, 0)
      2. arm below 90: raise the arm n deg, turn the base a full circle in steps; the
         next circle turns the other way (-180 -> +180, then +180 -> -180, ...) so the
         phone cable never winds more than half a turn
      3. arm 90..<180: the base stays within +-upper_base_limit_deg (clear of the leg):
         sweep +limit -> -limit, raise the arm, sweep back, ...
      4. one photo at the top (0, 180); the phone app then sends HOME (back to zero)

    Rows close to the sole or the top are small circles, so they get proportionally
    fewer base steps (even spacing over the foot)."""
    p = cfg.scan.ring_presets.get(quality)
    if not p:
        raise ValueError(f"Unknown quality '{quality}'. Choose from {list(cfg.scan.ring_presets)}")
    arm_step, base_step = float(p["arm_step_deg"]), float(p["base_step_deg"])
    lim = float(cfg.scan.upper_base_limit_deg)

    lower = []
    a = arm_step
    while a < 90.0 - 1e-6:
        lower.append(a)
        a += arm_step
    upper = []
    a = 90.0
    while a < 180.0 - 1e-6:
        upper.append(a)
        a += arm_step

    moves: list[tuple[float, float]] = [(0.0, 0.0)]             # (base, arm)
    caps = bool(getattr(cfg.scan, "end_caps", True))
    h = base_step / 2.0                                          # half a step either side of an end
    # Alternate full circles; pick the first direction so the last one ends near +180,
    # right next to where the first upper sweep starts (+limit).
    for i, a in enumerate(lower):
        n = max(4, round(360.0 * math.sin(math.radians(a)) / base_step))
        step = 360.0 / n
        forward = (len(lower) - 1 - i) % 2 == 0                 # last ring is forward
        bases = [-180.0 + k * step for k in range(n)]
        if caps and 40.0 <= a < 90.0:
            # end caps: extra views just either side of the toe (base 0) and heel (base 180)
            bases += [-h, h, -180.0 + h, 180.0 - h]
        if forward:      # -180 -> +180 (angles in [-180, 180))
            bases = sorted({round(b, 2) for b in bases})
        else:            # +180 -> -180 (the same directions, written in (-180, 180])
            bases = sorted({round(180.0 if b <= -180.0 else b, 2) for b in bases}, reverse=True)
        moves += [(b, a) for b in bases]
    for i, a in enumerate(upper):
        n = max(2, round(2 * lim * math.sin(math.radians(a)) / base_step) + 1)
        bases = [float(b) for b in np.linspace(-lim, lim, n)]
        if caps and a <= 135.0:
            bases += [-h, h]                                     # toe end, from above the side
        bases = sorted({round(b, 2) for b in bases}, reverse=(i % 2 == 0))
        moves += [(b, a) for b in bases]
    moves.append((0.0, 180.0))

    wps = []
    for k, (b, a) in enumerate(moves):
        b, a = round(b, 2), round(a, 2)
        pose = pose_from_motor(b, a, cfg.arm)
        wps.append(Waypoint(k, round(pose.azimuth_deg, 3), round(pose.polar_deg, 3), b, a,
                            f"MOVE {b:.2f} {a:.2f}").to_dict())
    return {"quality": quality, "pattern": "rings", "arm_step_deg": arm_step, "base_step_deg": base_step,
            "upper_base_limit_deg": lim, "waypoints": wps, "count": len(wps),
            "skipped_unreachable": 0, "skipped_no_go": 0}
