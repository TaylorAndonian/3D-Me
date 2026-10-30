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
    """Maps a firmware MOVE angle (axis degrees) to a joint angle (degrees).

    joint_deg = motor_deg * scale + offset_deg
    min_deg / max_deg are limits in *joint* degrees (what the planner may use).
    """
    scale: float = 1.0
    offset_deg: float = 0.0
    min_deg: float = 0.0
    max_deg: float = 360.0

    def to_joint(self, motor_deg: float) -> float:
        return motor_deg * self.scale + self.offset_deg

    def to_motor(self, joint_deg: float) -> float:
        return (joint_deg - self.offset_deg) / self.scale

    # backwards-compatible name
    to_sphere = to_joint


@dataclass
class ArmConfig:
    """Arm geometry. Defaults are measured from the 3D-Me 1.2 Fusion model
    (Hardware/CAD/STEP/3D-Me_1.2/3D-ME_1.2_v2.step).

    kind = "pan_tilt" (3D-Me 1.2): joint 1 turns about the vertical axis; joint 2's
    axis is horizontal and passes through joint 1's axis. The point where the two
    axes cross is the scan centre (world origin). Joint 2 carries an L-shaped arm
    whose plate holds the phone at `radius_mm` from joint 2's axis, looking at it.

    kind = "sphere": the older ideal model, camera on a sphere around the centre.
    """
    kind: str = "pan_tilt"
    # Phone lens distance from joint 2's axis, mm (pan_tilt) or from the centre (sphere).
    # Estimate: arm-2 plate face is 144 mm from the axis (CAD), minus a typical phone.
    # It varies with how the user puts the phone in; the reconstruction tolerates that.
    radius_mm: float = 135.0
    # Where the lens sits along joint 2's axis, measured from the scan centre, mm (estimate).
    # Negative = toward joint 2's gearbox. CAD: phone plate spans -190 .. -62 mm.
    camera_axial_mm: float = -100.0
    # Arm-2 plate extent along joint 2's axis and its distance from the axis, mm.
    # Used to keep the whole plate (not just the lens) away from the leg.
    plate_axial_mm: list = field(default_factory=lambda: [-190.0, -62.0])
    plate_radius_mm: float = 155.0
    # Scan centre (axes crossing) in world coordinates, mm. CAD: 256.6 mm above the base plate.
    center_mm: list = field(default_factory=lambda: [0.0, 0.0, 0.0])
    # Joint 1 (firmware M1, base, 100 mm cycloidal 50:1): rotation about vertical, degrees.
    azimuth: AxisConfig = field(default_factory=lambda: AxisConfig(1.0, 0.0, -180.0, 180.0))
    # Joint 2 (firmware M2, 80 mm cycloidal 30:1): tilt, 0 = phone plate straight above
    # the axis (camera looking down). Full circle.
    polar: AxisConfig = field(default_factory=lambda: AxisConfig(1.0, 0.0, -180.0, 180.0))
    # Extra roll of the phone about its viewing axis, degrees. The server measures the
    # real value after the first scan and suggests it.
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
    default_leg_radius_mm: float = 70.0
    default_leg_axis: list = field(default_factory=lambda: [0.0, 0.0, 1.0])
    default_ankle_mm: list = field(default_factory=lambda: [0.0, 0.0, 30.0])


@dataclass
class ScanConfig:
    presets: dict = field(default_factory=lambda: {"quick": 96, "standard": 200, "fine": 312})
    # Discovery sweep: photos per ring, and the polar angle of each ring (degrees).
    # A ring above level sees the leg column; one below sees under the foot.
    discovery_count: int = 8
    discovery_polar_deg: list = field(default_factory=lambda: [50.0, 95.0])
    # "rings" = the fixed pattern (sole -> full base circles up to 90 deg -> +-limit
    # sweeps up to 180 deg -> top). "sphere" = the older leg-detecting planner.
    pattern: str = "rings"
    ring_presets: dict = field(default_factory=lambda: {
        "quick": {"arm_step_deg": 22.5, "base_step_deg": 45.0},
        "standard": {"arm_step_deg": 15.0, "base_step_deg": 30.0},
        "fine": {"arm_step_deg": 10.0, "base_step_deg": 20.0}})
    upper_base_limit_deg: float = 100.0   # base range once the arm is at/above 90 deg (leg side)
    end_caps: bool = True                  # extra photos facing the toe and heel ends


@dataclass
class ReconstructionConfig:
    # Cut the foot out of every photo (rembg U^2-Net) so the room is ignored. Needed
    # because the foot moves during a scan and the room does not.
    masking: bool = True
    # Match photos whose viewing directions (from the arm) differ by less than this...
    pair_max_angle_deg: float = 45.0
    # ...plus each photo with the next N taken (does not depend on the arm at all).
    sequential_overlap: int = 4
    # Arm positions are only a hint: 1-sigma of the position prior in bundle
    # adjustment, mm (robust loss, so bigger errors are ignored rather than obeyed).
    pose_prior_sigma_mm: float = 20.0
    # RANSAC tolerance when fitting photo-solved camera positions to the arm, mm.
    prior_align_tolerance_mm: float = 25.0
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
        _merge(cfg, yaml.safe_load(Path(path).read_text(encoding="utf-8")) or {})
    return cfg
