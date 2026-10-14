"""Simulates the phone: full scan flow against the API with synthetic photos.
python -m tests.test_server_flow"""
import io, sys, tempfile, time
import cv2
from fastapi.testclient import TestClient

from threedme.config import load_config
from threedme.kinematics import pose_from_motor
from threedme.server import create_app
from tests import synth

W, H, F = 800, 600, 420.0
cfg = load_config()
cfg.data_dir = tempfile.mkdtemp()
cfg.camera.params = ""                       # unknown intrinsics, like a real phone
c = TestClient(create_app(cfg))


def jpg(pose):
    ok, buf = cv2.imencode(".jpg", cv2.cvtColor(synth.render(pose, W, H, F), cv2.COLOR_RGB2BGR))
    return buf.tobytes()


def upload(sid, phase, wp):
    pose = pose_from_motor(wp["motor_1_deg"], wp["motor_2_deg"], cfg.arm)
    r = c.post(f"/sessions/{sid}/photos", files={"file": ("p.jpg", jpg(pose), "image/jpeg")},
               data={"phase": phase, "index": wp["index"], "motor_1_deg": wp["motor_1_deg"],
                     "motor_2_deg": wp["motor_2_deg"]})
    assert r.status_code == 200, r.text


assert c.get("/health").json()["ok"]
r = c.post("/sessions", json={"name": "synthetic foot"}).json()
sid, disc = r["session_id"], r["discovery"]
print("session", sid, "discovery", len(disc))
for wp in disc:
    upload(sid, "discovery", wp)
# synthetic camera focal is known only to the test; give analyze a hint like EXIF would
cfg.camera.params = f"{F},{W/2},{H/2},0"
a = c.post(f"/sessions/{sid}/analyze").json()
cfg.camera.params = ""
print("leg", a["leg"], a["diagnostics"])
plan = c.post(f"/sessions/{sid}/plan", json={"quality": "quick"}).json()
print("plan", plan["count"], "waypoints; first:", plan["waypoints"][0]["command"])
for wp in plan["waypoints"]:
    upload(sid, "scan", wp)
assert c.post(f"/sessions/{sid}/reconstruct", json={"dense": True}).status_code == 200
t0 = time.time()
while True:
    s = c.get(f"/sessions/{sid}").json()
    if s["state"] in ("done", "failed"):
        break
    time.sleep(2)
print("state", s["state"], "in", round(time.time() - t0), "s")
print(s["job"].get("result") or s["job"])
assert s["state"] == "done"
g = c.get(f"/sessions/{sid}/model.glb")
print("glb bytes", len(g.content), g.headers["content-type"])
assert g.content[:4] == b"glTF"
print("sessions:", c.get("/sessions").json())
print("index page", c.get("/").status_code)
print("OK")
