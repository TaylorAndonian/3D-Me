"""3D-Me processing server (FastAPI).

Run:  python -m threedme.server --config config.yaml
Then open http://<pc-ip>:8000/ in a browser, or point the Android app at it.

Scan flow (the phone drives it):
  POST /sessions                      -> session id + discovery waypoints
  POST /sessions/{id}/photos          (one per discovery waypoint, phase=discovery)
  POST /sessions/{id}/analyze         -> leg model (no-go zone)
  POST /sessions/{id}/plan            -> full-scan waypoints
  POST /sessions/{id}/photos          (one per waypoint, phase=scan)
  POST /sessions/{id}/reconstruct     -> starts the job
  GET  /sessions/{id}                 -> status / progress
  GET  /sessions/{id}/model.glb       -> result
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from pydantic import BaseModel

from . import __version__
from .config import Config, load_config
from .kinematics import pose_from_joints, pose_from_motor, pose_from_sphere
from .planner import LegModel, discovery_waypoints, plan_rings, plan_scan
from .analyze import analyze_leg
from .reconstruct import find_openmvs, run_pipeline

log = logging.getLogger("threedme.server")


# --------------------------------------------------------------------------- storage
class Store:
    """Sessions live on disk so nothing is lost if the server restarts."""

    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)
        self.lock = threading.RLock()

    def dir(self, sid: str) -> Path:
        d = self.root / sid
        if not (d / "session.json").exists():
            raise HTTPException(404, f"No session {sid}")
        return d

    def load(self, sid: str) -> dict:
        with self.lock:                      # never read while save() swaps the file
            return json.loads(self._read(self.dir(sid) / "session.json"))

    @staticmethod
    def _read(p: Path) -> str:
        for attempt in range(40):
            try:
                return p.read_text(encoding="utf-8")
            except PermissionError:          # Windows: file briefly held by antivirus/indexer
                time.sleep(0.05)
        return p.read_text(encoding="utf-8")

    def save(self, sid: str, data: dict):
        with self.lock:
            p = self.root / sid / "session.json"
            tmp = p.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
            # Windows refuses to replace a file another process has open (Defender,
            # search indexer, a viewer). Retry for up to ~5 s instead of failing the job.
            for attempt in range(100):
                try:
                    tmp.replace(p)
                    return
                except PermissionError:
                    time.sleep(0.05)
            tmp.replace(p)

    def update(self, sid: str, **changes) -> dict:
        with self.lock:
            s = self.load(sid)
            s.update(changes)
            s["updated"] = time.time()
            self.save(sid, s)
            return s

    def create(self, name: str) -> dict:
        sid = time.strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:4]
        (self.root / sid / "images").mkdir(parents=True)
        s = {"id": sid, "name": name or sid, "created": time.time(), "updated": time.time(),
             "state": "discovery", "photos": {}, "leg": None, "plan": None, "job": None}
        self.save(sid, s)
        return s

    def list(self) -> list[dict]:
        out = []
        for d in sorted(self.root.iterdir(), reverse=True):
            if (d / "session.json").exists():
                with self.lock:
                    s = json.loads(self._read(d / "session.json"))
                out.append({k: s.get(k) for k in ("id", "name", "state", "created")} |
                           {"photos": len(s.get("photos", {})),
                            "has_model": (d / "result" / "model.glb").exists() or
                            (d / "result" / "model_points.glb").exists()})
        return out


# --------------------------------------------------------------------------- API models
class NewSession(BaseModel):
    name: str = ""


class PlanRequest(BaseModel):
    quality: str = "standard"
    count: int | None = None
    use_default_leg: bool = False


class ReconstructRequest(BaseModel):
    mode: str = "auto"
    dense: bool = True


def create_app(cfg: Config) -> FastAPI:
    app = FastAPI(title="3D-Me processing server", version=__version__)
    store = Store(Path(cfg.data_dir) / "sessions")
    worker = ThreadPoolExecutor(max_workers=1)        # one reconstruction at a time

    # A job that was running when the server stopped can never finish: mark it failed
    # so the dashboard offers "Process again" instead of showing it as stuck.
    for item in store.list():
        try:
            s = store.load(item["id"])
            if (s.get("job") or {}).get("status") in ("queued", "running"):
                store.update(item["id"], state="failed",
                             job={**s["job"], "status": "failed",
                                  "error": "server stopped while processing; press Process again"})
        except Exception:
            log.exception("could not check session %s", item.get("id"))

    def photo_pose(p: dict):
        """Pose of a stored photo: exact joint angles when present (new sessions)."""
        if "j1_deg" in p:
            return pose_from_joints(p["j1_deg"], p["j2_deg"], cfg.arm)
        return pose_from_sphere(p["azimuth_deg"], p["polar_deg"], cfg.arm)

    @app.middleware("http")
    async def api_key(request: Request, call_next):
        key = cfg.server.api_key
        if key and request.url.path not in ("/", "/health") and \
                request.headers.get("x-api-key") != key and request.query_params.get("key") != key:
            return JSONResponse({"detail": "bad or missing x-api-key"}, status_code=401)
        return await call_next(request)

    # ----------------------------------------------------------------- info
    @app.get("/health")
    def health():
        return {"ok": True, "version": __version__, "openmvs": find_openmvs(cfg) is not None,
                "gpu": cfg.reconstruction.use_gpu}

    @app.get("/config")
    def get_config():
        return {"arm": cfg.to_dict()["arm"], "scan": cfg.to_dict()["scan"],
                "safety": cfg.to_dict()["safety"]}

    # ----------------------------------------------------------------- sessions
    @app.post("/sessions")
    def new_session(req: NewSession):
        s = store.create(req.name)
        # The fixed ring pattern needs no leg-finding sweep: it never enters the leg side.
        disc = [] if cfg.scan.pattern == "rings" else discovery_waypoints(cfg)
        return {"session_id": s["id"], "discovery": disc,
                "presets": cfg.scan.presets}

    @app.get("/sessions")
    def list_sessions():
        return store.list()

    @app.get("/sessions/{sid}")
    def get_session(sid: str):
        s = store.load(sid)
        phases = {}
        for p in s["photos"].values():
            phases[p["phase"]] = phases.get(p["phase"], 0) + 1
        return {k: v for k, v in s.items() if k != "photos"} | {"photo_counts": phases}

    @app.delete("/sessions/{sid}")
    def delete_session(sid: str):
        shutil.rmtree(store.dir(sid))
        return {"deleted": sid}

    @app.post("/sessions/{sid}/photos")
    async def upload_photo(sid: str, file: UploadFile = File(...), phase: str = Form(...),
                           index: int = Form(...),
                           motor_1_deg: float | None = Form(None), motor_2_deg: float | None = Form(None),
                           azimuth_deg: float | None = Form(None), polar_deg: float | None = Form(None)):
        """Store one photo. Send the angles the arm *reported* after the move:
        motor_1_deg / motor_2_deg (firmware axis degrees, preferred), or sphere
        azimuth_deg / polar_deg."""
        if phase not in ("discovery", "scan"):
            raise HTTPException(400, "phase must be 'discovery' or 'scan'")
        if motor_1_deg is not None and motor_2_deg is not None:
            pose = pose_from_motor(motor_1_deg, motor_2_deg, cfg.arm)
        elif azimuth_deg is not None and polar_deg is not None:
            pose = pose_from_sphere(azimuth_deg, polar_deg, cfg.arm)
        else:
            raise HTTPException(400, "send motor_1_deg+motor_2_deg or azimuth_deg+polar_deg")
        azimuth_deg, polar_deg = pose.azimuth_deg, pose.polar_deg
        d = store.dir(sid)
        name = f"{phase[0]}_{index:03d}.jpg"
        data = await file.read()
        if len(data) < 1000:
            raise HTTPException(400, "photo is empty or truncated")
        (d / "images" / name).write_bytes(data)
        with store.lock:
            s = store.load(sid)
            s["photos"][name] = {"phase": phase, "index": index,
                                 "j1_deg": pose.j1_deg, "j2_deg": pose.j2_deg,
                                 "azimuth_deg": azimuth_deg, "polar_deg": polar_deg}
            if phase == "scan" and s["state"] in ("planned", "discovery", "analyzed"):
                s["state"] = "scanning"
            store.save(sid, s)
        return {"stored": name, "bytes": len(data), "azimuth_deg": azimuth_deg, "polar_deg": polar_deg}

    # ----------------------------------------------------------------- analyze / plan
    @app.post("/sessions/{sid}/analyze")
    def analyze(sid: str):
        d, s = store.dir(sid), store.load(sid)
        photos = [(d / "images" / n, photo_pose(p))
                  for n, p in sorted(s["photos"].items()) if p["phase"] == "discovery"]
        leg, diag = analyze_leg(photos, cfg)
        store.update(sid, leg=leg.to_dict(), analyze=diag, state="analyzed")
        return {"leg": leg.to_dict(), "diagnostics": diag}

    @app.post("/sessions/{sid}/plan")
    def plan(sid: str, req: PlanRequest):
        s = store.load(sid)
        leg = LegModel.from_dict(s["leg"]) if s.get("leg") and not req.use_default_leg \
            else LegModel.default(cfg)
        try:
            p = plan_rings(cfg, req.quality) if cfg.scan.pattern == "rings" \
                else plan_scan(cfg, leg, req.quality, req.count)
        except ValueError as e:
            raise HTTPException(400, str(e))
        store.update(sid, plan=p, state="planned")
        return p

    # ----------------------------------------------------------------- reconstruct
    def _job(sid: str, req: ReconstructRequest):
        d = store.dir(sid)

        def progress(stage, frac):
            store.update(sid, job={"status": "running", "stage": stage,
                                   "progress": round(frac, 3), "started": started})

        started = time.time()
        try:
            s = store.load(sid)
            poses = {n: photo_pose(p) for n, p in s["photos"].items()}
            (d / "poses.json").write_text(json.dumps(
                {n: {k: p[k] for k in ("j1_deg", "j2_deg", "azimuth_deg", "polar_deg") if k in p}
                 for n, p in s["photos"].items()},
                indent=1))
            res = run_pipeline(d / "images", d / "result", cfg, poses, req.mode, req.dense, progress)
            store.update(sid, state="done", job={"status": "done", "progress": 1.0,
                                                 "started": started, "result": res.to_dict()})
        except Exception as exc:
            log.exception("reconstruction failed")
            store.update(sid, state="failed", job={"status": "failed", "error": str(exc),
                                                   "started": started})

    @app.post("/sessions/{sid}/reconstruct")
    def reconstruct(sid: str, req: ReconstructRequest | None = None):
        req = req or ReconstructRequest()
        s = store.load(sid)
        if s.get("job") and s["job"].get("status") in ("queued", "running"):
            raise HTTPException(409, "reconstruction already running")
        if len(s["photos"]) < 3:
            raise HTTPException(400, "need photos first")
        store.update(sid, state="processing", job={"status": "queued", "progress": 0.0})
        worker.submit(_job, sid, req)
        return {"queued": sid}

    def _file(sid: str, *names):
        d = store.dir(sid) / "result"
        for n in names:
            if (d / n).exists():
                return d / n
        raise HTTPException(404, "not ready")

    @app.get("/sessions/{sid}/model.glb")
    def model(sid: str):
        return FileResponse(_file(sid, "model.glb", "model_points.glb"),
                            media_type="model/gltf-binary", filename=f"{sid}.glb")

    @app.get("/sessions/{sid}/points.ply")
    def points(sid: str):
        return FileResponse(_file(sid, "sparse_points.ply"), filename=f"{sid}.ply")

    @app.get("/", response_class=HTMLResponse)
    def index():
        return (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")

    return app


def main():
    ap = argparse.ArgumentParser(description="3D-Me processing server")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--host", default=None)
    ap.add_argument("--port", type=int, default=None)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(a.config)
    import uvicorn
    uvicorn.run(create_app(cfg), host=a.host or cfg.server.host, port=a.port or cfg.server.port)


if __name__ == "__main__":
    main()
