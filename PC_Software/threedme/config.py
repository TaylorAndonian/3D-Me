"""Configuration for the 3D-Me processing server.

Everything physical lives here so the code never hard-codes the arm. Lengths in the
YAML file are millimetres (easy to measure with calipers); internally the server
works in metres so the final GLB is in glTF's native unit.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from pathlib import Path
import yaml


@dataclass
class AxisConfig:
    """Maps a firmware MOVE angle (degrees) to a sphere angle (degrees).

    sphere_deg = motor_deg * scale + offset_deg
    min_deg / max_deg are limits in *sphere* degrees (what the planner may use).
    """
    scale: float = 1.0
    offset_deg: float = 0.0
    min_deg: float = 0.0
    max_deg: float = 360.0

    def to_sphere(self, motor_deg: float) -> float:
        return motor_deg * self.scale + self.offset_deg

    def to_motor(self, sphere_deg: float) -> float:
        return (sphere_deg - self.offset_deg) / self.scale


@dataclass
class ArmConfig:
    # Distance from the scan centre to the phone's lens, mm.
    radius_mm: float = 250.0
    # Scan centre in world coordinates (world Z is up), mm. Normally 0,0,0.
    center_mm: list = field(default_factory=lambda: [0.0, 0.0, 0.0])
    # Axis 1 (firmware M1): azimuth, rotation about the vertical axis.
    azimuth: AxisConfig = field(default_factory=lambda: AxisConfig(1.0, 0.0, -175.0, 175.0))
    # Axis 2 (firmware M2): polar angle measured from straight up.
    # 0 = above the foot, 90 = level with it, 180 = directly under the sole.
    polar: AxisConfig = field(default_factory=lambda: AxisConfig(1.0, 0.0, 20.0, 160.0))
    # Extra roll of the phone about its viewing axis, degrees (0 = phone "up" points
    # toward the top of the sphere).
    camera_roll_deg: float = 0.0
    # Order of angles in the firmware MOVE command: "azimuth,polar" or "polar,azimuth".
    move_order: str = "azimuth,polar"


@dataclass
class CameraConfig:
    # COLMAP camera model. SIMPLE_RADIAL is a good default for phone main cameras.
    model: str = "SIMPLE_RADIAL"
    # Known intrinsics as a COLMAP param string, e.g. "2900,2000,1500,0.01".
    # Leave empty to start from EXIF and refine during bundle adjustment.
    params: str = ""
    # Downscale photos to this max side before processing (0 = keep originals).
    max_image_size: int = 2400


@dataclass
class SafetyConfig:
    # Space to keep between the phone/arm tip and the leg, mm.
    leg_clearance_mm: float = 60.0
    # Fallback leg model used until /analyze has run: a vertical cylinder.
    default_leg_radius_mm: float = 60.0
    default_leg_axis: list = field(default_factory=lambda: [0.0, 0.0, 1.0])
    default_ankle_mm: list = field(default_factory=lambda: [-40.0, 0.0, 30.0])


@dataclass
class ScanConfig:
    presets: dict = field(default_factory=lambda: {"quick": 96, "standard": 200, "fine": 312})
    # Discovery sweep: photos per ring, and the polar angle of each ring (degrees).
    # A ring above level sees the leg column; one below sees under the foot.
    discovery_count: int = 8
    discovery_polar_deg: list = field(default_factory=lambda: [70.0, 105.0])


@dataclass
class ReconstructionConfig:
    # Only match image pairs whose viewing directions differ by less than this.
    # Uses the known arm poses instead of matching every pair (much faster).
    pair_max_angle_deg: float = 40.0
    # How far bundle adjustment may move a camera from its arm pose, mm (1-sigma).
    pose_prior_sigma_mm: float = 3.0
    # Paths to OpenMVS binaries; empty = look on PATH. Dense mesh is skipped if missing.
    openmvs_bin_dir: str = ""
    use_gpu: bool = False


@dataclass
class ServerConfig:
    host: str = "0.0.0.0"
    port: int = 8000
    # Optional shared secret. If set, the phone must send it as the x-api-key header.
    api_key: str = ""


@dataclass
class Config:
    server: ServerConfig = field(default_factory=ServerConfig)
    arm: ArmConfig = field(default_factory=ArmConfig)
    camera: CameraConfig = field(default_factory=CameraConfig)
    safety: SafetyConfig = field(default_factory=SafetyConfig)
    scan: ScanConfig = field(default_factory=ScanConfig)
    reconstruction: ReconstructionConfig = field(default_factory=ReconstructionConfig)
    data_dir: str = "data"

    def to_dict(self) -> dict:
        return asdict(self)


def _merge(dc, values: dict):
    for key, val in (values or {}).items():
        if not hasattr(dc, key):
            raise KeyError(f"Unknown config key: {key}")
        cur = getattr(dc, key)
        if hasattr(cur, "__dataclass_fields__") and isinstance(val, dict):
            _merge(cur, val)
        else:
            setattr(dc, key, val)
    return dc


def load_config(path: str | Path | None = None) -> Config:
    cfg = Config()
    if path and Path(path).exists():
        _merge(cfg, yaml.safe_load(Path(path).read_text()) or {})
    return cfg
