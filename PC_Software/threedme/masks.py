"""masks.py — cut the foot out of every photo before photogrammetry.

Why: the foot moves during a scan, the room does not. Structure-from-motion follows
whatever is consistent across photos, so with the room in view it locks onto the
room (which is rigid relative to the arm) and the foot comes out smeared or missing.
This is the classic turntable problem; Meshroom, 3DF Zephyr, Artec Studio and
RealityScan all solve it the same way: mask the background so only the subject is
used. Then every camera pose is solved *relative to the foot*, which absorbs any
rigid foot movement automatically.

Masks use COLMAP's convention: an 8-bit PNG named "<photo name>.png" (s_000.jpg ->
s_000.jpg.png), white = foot, black = ignore. They are computed in the photo's raw
pixel orientation (COLMAP and OpenMVS ignore the EXIF rotation flag).

Segmentation: U^2-Net salient-object model via `rembg` (CPU, ~0.6 s per photo,
model downloaded once, ~170 MB). The camera always looks at the scan centre, so the
blob closest to the image centre is kept and smaller unrelated blobs (the other leg,
furniture) are dropped. If rembg is not installed, masking is skipped with a warning.
"""
from __future__ import annotations

import logging
from pathlib import Path

import numpy as np

log = logging.getLogger("threedme.masks")

WORK_SIZE = 1024          # segmentation runs on a downscaled copy


def available() -> bool:
    try:
        import rembg  # noqa: F401
        return True
    except Exception:
        return False


def _keep_central_blobs(m: np.ndarray) -> np.ndarray:
    """Keep the connected blob(s) that the image centre falls in or is closest to."""
    import cv2
    n, lab, stats, cent = cv2.connectedComponentsWithStats(m.astype(np.uint8), 8)
    if n <= 2:
        return m
    h, w = m.shape
    c = np.array([w / 2, h / 2])
    best, best_score = None, None
    for i in range(1, n):
        area = stats[i, cv2.CC_STAT_AREA]
        if area < 0.002 * h * w:
            continue
        ys, xs = np.nonzero(lab == i)
        d = np.min(np.hypot(xs - c[0], ys - c[1])) / max(h, w)      # 0 if it covers the centre
        score = d - 0.5 * area / (h * w)
        if best_score is None or score < best_score:
            best, best_score = i, score
    if best is None:
        return m
    keep = lab == best
    # Also keep big blobs touching the chosen one's bounding box (foot split by a lace shadow).
    x, y, bw, bh = stats[best, :4]
    for i in range(1, n):
        if i == best or stats[i, cv2.CC_STAT_AREA] < 0.02 * h * w:
            continue
        cx, cy = cent[i]
        if x - 0.1 * bw <= cx <= x + 1.1 * bw and y - 0.1 * bh <= cy <= y + 1.1 * bh:
            keep |= lab == i
    return keep


class Segmenter:
    def __init__(self, model: str = "u2net"):
        from rembg import new_session
        self.session = new_session(model)

    def mask(self, path: Path) -> np.ndarray:
        """Foot mask (bool, full photo size, raw pixel orientation)."""
        import cv2
        from rembg import remove
        from PIL import Image
        bgr = cv2.imread(str(path), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
        h, w = bgr.shape[:2]
        s = WORK_SIZE / max(h, w)
        small = cv2.resize(bgr, (round(w * s), round(h * s)), interpolation=cv2.INTER_AREA)
        # numpy input -> rembg does not apply any EXIF rotation
        m = remove(Image.fromarray(cv2.cvtColor(small, cv2.COLOR_BGR2RGB)), session=self.session,
                   only_mask=True, post_process_mask=True)
        m = np.asarray(m) > 127
        m = _keep_central_blobs(m)
        m = cv2.resize(m.astype(np.uint8) * 255, (w, h), interpolation=cv2.INTER_LINEAR) > 127
        return m


def make_masks(image_dir: Path, names: list[str], mask_dir: Path, erode_frac: float = 0.006,
               model: str = "u2net", progress=None) -> dict[str, float]:
    """Write COLMAP masks for all photos (skips ones already done). Returns the foot
    fraction of each photo. Masks are eroded slightly so features on the silhouette
    edge (half foot, half background) are not used."""
    import cv2
    mask_dir.mkdir(parents=True, exist_ok=True)
    seg = None
    cover = {}
    for k, n in enumerate(names):
        out = mask_dir / f"{n}.png"
        if out.exists():
            m = cv2.imread(str(out), cv2.IMREAD_GRAYSCALE) > 127
        else:
            seg = seg or Segmenter(model)
            m = seg.mask(image_dir / n)
            frac = m.mean()
            if frac < 0.01 or frac > 0.92:
                # Segmentation failed on this photo: fall back to a centred ellipse
                # (the camera always looks at the scan centre).
                h, w = m.shape
                m = np.zeros((h, w), np.uint8)
                cv2.ellipse(m, (w // 2, h // 2), (int(w * 0.33), int(h * 0.38)), 0, 0, 360, 1, -1)
                m = m.astype(bool)
                log.warning("mask fallback (ellipse) for %s: segmented %.0f%%", n, frac * 100)
            if erode_frac > 0:
                r = max(1, int(erode_frac * max(m.shape)))
                m = cv2.erode(m.astype(np.uint8), cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1))) > 0
            cv2.imwrite(str(out), m.astype(np.uint8) * 255)
        cover[n] = float(m.mean())
        if progress and k % 10 == 0:
            progress(k / len(names))
    return cover


def dilate_masks(mask_dir: Path, names: list[str], out_dir: Path, frac: float = 0.02):
    """Wider masks for dense matching: keep a margin around the silhouette."""
    import cv2
    out_dir.mkdir(parents=True, exist_ok=True)
    for n in names:
        m = cv2.imread(str(mask_dir / f"{n}.png"), cv2.IMREAD_GRAYSCALE)
        if m is None:
            continue
        r = max(1, int(frac * max(m.shape)))
        m = cv2.dilate(m, cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * r + 1, 2 * r + 1)))
        cv2.imwrite(str(out_dir / n), m)          # same file name as the photo (for undistortion)
