# 3D-Me system protocol (v2, 2026-10-14)

Three programs, two links:

```
 Android app (orchestrator) ──TCP :23, ASCII lines──▶  arm firmware (XIAO ESP32-C3)
        │
        └──────────────HTTP :8000, JSON + multipart──▶  PC server (threedme)
```

The phone drives every scan: it asks the server where to go, moves the arm there, takes the
photo, and uploads it together with the angles the **arm reported** after the move.

## 1. Arm (firmware v2.0.0)

- Transport: TCP port 23 (mDNS `footscanner.local`, service `_3dme._tcp`), USB serial 115200,
  or `GET http://footscanner.local/api?c=<command>` (no WAIT over HTTP).
- One command per line (`\n`). Keywords are case-insensitive, arguments keep their case.
- **Every reply is exactly one line starting with `OK` or `ERR`.** On TCP connect the arm sends a
  banner line `OK 3D-Me arm fw=2.0.0`.
- Angles are **axis degrees** (after the gearbox). Axis 1 = azimuth, axis 2 = polar.
- There are no endstops. The reference is set with `ZERO` at the zero pose and saved in flash.

| Command | Reply | Notes |
|---|---|---|
| `PING` | `OK PONG` | |
| `VERSION` | `OK fw=2.0.0 board=1.0.0 uptime_s=…` | |
| `STATUS` | `OK state=IDLE\|MOVING\|RELEASED ref=YES\|RESTORED\|NO az=… pol=… target_az=… target_pol=… tmc=OK\|FAIL mode=STA ssid=… ip=… rssi=…` | always answers, even while moving |
| `POS` | `OK az=12.345 pol=67.890` | |
| `MOVE <az> <pol>` | `OK` immediately | `ERR BUSY`, `ERR NOT_REFERENCED`, `ERR LIMIT …`, `ERR TMC …` |
| `MOVR <daz> <dpol>` | `OK` | relative |
| `WAIT [timeout_ms]` | `OK az=… pol=…` when motion has stopped | `ERR TIMEOUT …`; default 120000 ms |
| `HOME` | `OK` | moves to 0,0 (needs reference) |
| `JOG AZ\|POL <deg>` | `OK` | works without a reference, ignores limits, max 90°/command |
| `ZERO [az pol]` | `OK az=… pol=…` | "the arm is now at az,pol" (default 0 0); sets ref=YES. Alias `CALIBRATE` |
| `STOP` / `ESTOP` | `OK` | decelerate / immediate |
| `RELEASE` | `OK …` | motors off, reference cleared |
| `ENABLE` | `OK` | motors on |
| `TMC` / `TMC INIT` / `TMC SG` | `OK az=OK(ver=0x21,ustep=16,ma=…) pol=…` | `SG` = StallGuard readings |
| `SET <key> <value>` | `OK key=value` | saved in flash; keys below |
| `GET <key>\|ALL` | `OK key=value …` | |
| `LED RED\|GREEN ON\|OFF\|AUTO` | `OK` | |
| `WIFI STATUS\|SCAN\|CONNECT <ssid> [pass]\|FORGET\|AP` | `OK …` | CONNECT/FORGET reboot |
| `OTA`, `REBOOT`, `FACTORY_RESET`, `HELP` | `OK …` | |

Settings keys: `az.ratio az.invert az.min az.max pol.ratio pol.invert pol.min pol.max spr
microsteps speed accel current hold stealth restore tmc_override hostname`.

Typical move: `MOVE 45 120` → `OK`, then `WAIT 60000` → `OK az=45.000 pol=120.000`.

## 2. Server (threedme 0.1.0)

Base URL `http://<pc>:8000`. Optional header `x-api-key` if `server.api_key` is set.

| Method & path | Body | Returns |
|---|---|---|
| `GET /health` | | `{ok, version, openmvs, gpu}` |
| `GET /config` | | arm geometry, scan presets, safety settings |
| `POST /sessions` | `{name}` | `{session_id, discovery: [Waypoint], presets}` |
| `POST /sessions/{id}/photos` | multipart: `file` (JPEG with EXIF), `phase` = `discovery`\|`scan`, `index`, `motor_1_deg`, `motor_2_deg` (or `azimuth_deg`, `polar_deg`) | `{stored, …}` |
| `POST /sessions/{id}/analyze` | | `{leg: {ankle_mm, axis, radius_mm, source}, diagnostics}` |
| `POST /sessions/{id}/plan` | `{quality: quick\|standard\|fine, count?, use_default_leg?}` | `{waypoints: [Waypoint], count, skipped_no_go, …}` |
| `POST /sessions/{id}/reconstruct` | `{mode?: auto\|hybrid\|posed\|unposed, dense?: true}` | `{queued}` |
| `GET /sessions/{id}` | | `{state, job: {status, stage, progress, result\|error}, leg, plan, photo_counts}` |
| `GET /sessions/{id}/model.glb` | | textured mesh (OpenMVS) or coloured point cloud |
| `GET /sessions/{id}/points.ply` | | sparse points |
| `GET /sessions`, `DELETE /sessions/{id}`, `GET /` (dashboard) | | |

Waypoint: `{index, azimuth_deg, polar_deg, motor_1_deg, motor_2_deg, command: "MOVE 36.29 27.70"}` —
the phone sends `command` to the arm verbatim.

Session states: `discovery → analyzed → planned → scanning → processing → done | failed`.

## 3. Coordinates

World origin = scan centre, Z up, metres. Sphere angles: azimuth about Z from +X; polar from +Z
(0 = camera above the foot looking down, 90 = level, 180 = under the sole). The camera sits at
`arm.radius_mm` and looks at the centre. `sphere = motor × scale + offset_deg` per axis
(`config.yaml`), so the firmware zero pose must be polar 0 unless an offset is configured.
