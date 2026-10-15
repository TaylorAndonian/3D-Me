# Scan 2026-10-15 15:02 — bare foot with marker dots, fine preset, ultra-wide — FIRST TEXTURED MESH

Session `20261015-150209-3f9a`, 199 photos taken 15:02:12–15:11:50 (~10 min), server 0.4.0.

| Metric | Value | vs. 14:24 scan (no dots) |
|---|---|---|
| Photos registered | 199 / 199 | same |
| Sparse points kept | 766 | 24 |
| Arm pose vs photos | 6.1 mm mean (54 max) | 5.4 mm |
| Dense points (OpenMVS) | 563 k | 0 |
| Mesh | 273 k vertices, 545 k faces, textured (4096² atlas) | none |
| Processing | 19 min | — |

Result: one connected surface patch ≈165 × 111 × 68 mm — part of the foot (sole/side), not the whole foot.
Most likely cause: the unsupported foot moved during the 10-minute scan, so only one region stayed
consistent. The dots clearly helped (32× more points kept).

Bug found: TextureMesh writes the texture as model_0.png next to the GLB; the server copied only the GLB
→ untextured on the dashboard. Fixed: the GLB is re-packed with the texture embedded.

Next: support the calf so the foot hangs still, standard preset + faster arm/settle (~3 min scan).
