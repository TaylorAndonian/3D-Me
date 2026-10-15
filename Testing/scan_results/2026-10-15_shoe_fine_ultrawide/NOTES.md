# Scan 2026-10-15 10:01 — shoe, fine preset, ultra-wide — FIRST PROMISING RESULT

Session `20261015-100145-b9f8` (server data folder). Photos not committed (169 × ~1.5 MB);
see `contact_sheet.jpg` (labels: photo number, base angle b, arm angle a).

## Setup
| Item | Value |
|---|---|
| Arm firmware | v2.2.0 (step/dir, no UART), zero = arm down, camera under the sole looking up, toes toward the back of the arm |
| Phone / app | Pixel 9a, 3D-Me Scan v0.3, **ultra-wide 0.5x** (EXIF focal 1.835 mm), 4000×3000 |
| Server | v0.3.0, ring pattern, **fine** preset (arm 10°, base 20°) → 169 photos |
| Subject | shoe hanging on a string at the scan centre, room background |

## Result (`result.json`)
| Metric | Value | Comment |
|---|---|---|
| Photos registered | **161 / 169** | SfM joined almost everything (earlier scans: 0–40 %) |
| Points (sparse) | 4,276 | mostly the sole + lower sides; black fabric upper too plain |
| Reprojection error | 1.28 px | good |
| Track length | 4.8 | good |
| Arm pose vs photos | **24.7 mm mean, 82 mm max** | lens position estimate (radius 135 / axial −100 mm) is off → calibrate |
| Phone roll in mount | −172° | phone sits upside down → `camera_roll_deg: 180` set in config |
| Mount tilt | 23° | camera not aimed exactly at the arm axis |
| Size (PCA 1–99 %) | 184 × 130 × 99 mm | scale depends on the arm-pose alignment, so not trusted yet |
| Processing time | 393 s (PC) | |

Processing finished but the job was reported "failed": Windows refused the session-file swap
("Access is denied") → fixed in server 0.3.1 (retry).

## What changed since the failed scans
- Oct 14 21:40 (94 photos, old planner): zero pose set upside down, server crashed (guided matching OOM) → both fixed.
- Oct 15 09:32 (36 photos, quick, 1x lens): 0 points — too little overlap at 45° steps, phone upside down.
- This scan: fine preset + ultra-wide lens → overlap good enough for SfM.

## Next
1. Calibrate lens position (radius / axial offset / tilt) from this scan's SfM cameras.
2. Dense textured mesh with OpenMVS.
3. Plain backdrop + lighting; more texture on the subject.

## Dense model (OpenMVS 2.4.0, reprocessed 11:00, 28 min on the PC)
| Step | Result |
|---|---|
| DensifyPointCloud | 3.10 M points (11 min) |
| ReconstructMesh | 1.42 M vertices, 2.85 M faces |
| RefineMesh | crashed (several views "not enough images in view") → now optional in the server |
| TextureMesh | not reached → next run textures the unrefined mesh |

`shoe_mesh.glb` = that mesh cropped to the shoe, simplified to 300 k faces and coloured from the dense
cloud (227 × 183 × 102 mm, scale not yet trusted). `shoe_mesh_views.png` = top / sole / side / 3⁄4.
The **sole with its tread pattern is reconstructed clearly**; sides are partial, the black fabric upper is thin.
