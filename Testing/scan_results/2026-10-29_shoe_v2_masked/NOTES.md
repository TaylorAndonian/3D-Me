# Scan 2026-10-29 19:24: foot in a Vans shoe, fine pattern, cluttered room

Session `20261029-192409-723b`: 197 of 199 photos (the last 2 never uploaded). Pixel 9a ultrawide
(1.835 mm lens), 4000×3000, 1/30 s exposure.

## v1 result (server 0.4.0)
- 197/197 photos "registered", but the sole came out **twice** (two offset layers) and the shape was smeared.
- Cause: features were matched over the whole photo. The room behind the foot is rigid with the arm,
  so structure-from-motion followed the room and the foot, which kept moving, came out smeared.
- 72 min total (20 min matching 2601 pairs at 12 000 features per photo).

## v2 result (server 0.5.0, same photos, sparse only)
- Foot masks (U²-Net): 196/197 ok, 1 fell back to a centred ellipse. See `mask_samples.jpg`.
- One coherent shoe + sock: single sole outline, laces visible. See `compare_v1_v2.png`.
- 171/197 photos used; 26 left out because they did not fit (mostly views with little foot in them).
- **Foot motion during the scan: typical 11 mm, max 33 mm** (`motion.json`, per photo).
- Scale check from consecutive photos agrees with the arm to 0.3 %.
- Axis check: the base turns the other way from what config.yaml assumes (`az.invert`), as on earlier scans.

## To check
- **Size:** the model is about 16 cm long, foot plus sock. If the shoe is really ~27 cm, `arm.radius_mm`
  (135) is too small. Measure the shoe and the lens-to-axis distance.
- 1/30 s exposure on a moving arm can blur photos: give the arm settle time, or lock a faster shutter.
