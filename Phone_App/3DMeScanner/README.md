# 3D-Me Scanner (Android)

Runs on the phone mounted on the arm (built for the Pixel 9, any Android 10+ phone works).
The phone drives the whole scan: moves the arm, takes each photo, uploads it to the PC server.

## Build
Open this folder (`Phone_App/3DMeScanner`) in Android Studio (Ladybug or newer), let Gradle sync,
plug in the phone with USB debugging on, press Run.
Stack: Kotlin 2.0, Jetpack Compose (Material 3), CameraX 1.4, OkHttp. minSdk 29, targetSdk 35.

> This project was written without an Android SDK available, so it has **not been compiled yet**.
> Expect to fix small things on the first sync/build; the scan logic itself was exercised end to end
> by `PC_Software/tools/sim_phone.py`, which follows the same steps.

## Use
1. **Setup tab:** server URL (`http://<pc-ip>:8000`, press Test), arm address
   (`footscanner.local:23` or `<arm-ip>:23`, press Check).
2. Jog the arm to its zero pose (camera straight above the foot) → **Set zero**. Only needed after
   the motors were released or moved by hand; the arm remembers it across reboots.
3. Pick quality (quick ≈ 80, standard ≈ 180, fine ≈ 280 photos).
4. **Scan tab → Start scan.** Phases: discovery sweep (16 photos) → server finds the leg → full scan
   → uploads finish → server builds the model.
5. **Results tab:** the server dashboard with a 3D viewer.

## What the app does for photo quality
- Exposure and white balance are metered once and **locked** for the whole scan.
- Autofocus at the centre before every photo (or lock focus at the arm radius: Setup switch).
- Waits `settle` ms after each move so the arm stops swinging (default 400 ms).
- Uploads in the background while the arm moves to the next spot (up to 6 photos queued).
- Sends the angles the arm actually **reported** after each move, not the requested ones.

## Files
- `ArmClient.kt` – TCP line protocol to the firmware (see `PROTOCOL.md`)
- `ServerClient.kt` – HTTP API of the PC server
- `CameraController.kt` – CameraX + Camera2 interop (AE/AWB lock, focus)
- `ScanViewModel.kt` – the scan sequence and upload queue
- `MainActivity.kt` – Compose UI (Setup / Scan / Results)

Testing without the arm: run `python tools/fake_arm.py --referenced` on the PC and set the arm
address to `<pc-ip>:2323`.
