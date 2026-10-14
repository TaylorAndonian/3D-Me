"""Does exactly what the Android app does, from a PC, with rendered photos.
Use it to test a server + arm (real or fake) end to end.

    python tools/fake_arm.py --referenced &
    python -m threedme.server &
    python tools/sim_phone.py --arm 127.0.0.1:2323 --server http://127.0.0.1:8000
"""
import argparse
import socket
import sys
import time
from pathlib import Path

import cv2
import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from threedme.config import load_config                      # noqa: E402
from threedme.kinematics import pose_from_motor              # noqa: E402
from tests import synth                                      # noqa: E402


class ArmLink:
    def __init__(self, hostport):
        host, port = hostport.rsplit(":", 1)
        self.s = socket.create_connection((host, int(port)), timeout=5)
        self.f = self.s.makefile("rw", newline="\n")
        print("arm:", self.f.readline().strip())

    def cmd(self, line, timeout=5.0):
        self.s.settimeout(timeout)
        self.f.write(line + "\n"); self.f.flush()
        r = self.f.readline().strip()
        if not r.startswith(("OK", "ERR")):
            raise RuntimeError(f"bad reply {r!r}")
        return r

    @staticmethod
    def kv(reply):
        return dict(p.split("=", 1) for p in reply.split() if "=" in p)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arm", default="127.0.0.1:2323")
    ap.add_argument("--server", default="http://127.0.0.1:8000")
    ap.add_argument("--quality", default="quick")
    ap.add_argument("--settle-ms", type=int, default=100)
    a = ap.parse_args()
    cfg = load_config()
    arm = ArmLink(a.arm)
    http = httpx.Client(base_url=a.server, timeout=120)
    st = arm.kv(arm.cmd("STATUS"))
    if st.get("ref") == "NO":
        sys.exit("arm not referenced: jog to the zero pose and send ZERO")

    def shoot(phase, wp):
        r = arm.cmd(wp["command"])
        if r.startswith("ERR"):
            raise RuntimeError(f"{wp['command']} -> {r}")
        pos = arm.kv(arm.cmd("WAIT 60000", timeout=65))
        time.sleep(a.settle_ms / 1000)
        m1, m2 = float(pos["az"]), float(pos["pol"])
        img = synth.render(pose_from_motor(m1, m2, cfg.arm), 800, 600, 600.0)
        ok, buf = cv2.imencode(".jpg", cv2.cvtColor(img, cv2.COLOR_RGB2BGR))
        r = http.post(f"/sessions/{sid}/photos", files={"file": ("p.jpg", buf.tobytes(), "image/jpeg")},
                      data={"phase": phase, "index": wp["index"], "motor_1_deg": m1, "motor_2_deg": m2})
        r.raise_for_status()

    s = http.post("/sessions", json={"name": "sim phone"}).json()
    sid = s["session_id"]
    print("session", sid)
    for wp in s["discovery"]:
        shoot("discovery", wp)
    print("analyze:", http.post(f"/sessions/{sid}/analyze").json()["leg"])
    plan = http.post(f"/sessions/{sid}/plan", json={"quality": a.quality}).json()
    print("plan:", plan["count"], "waypoints")
    t0 = time.time()
    for k, wp in enumerate(plan["waypoints"]):
        shoot("scan", wp)
        print(f"\r{k + 1}/{plan['count']}", end="", flush=True)
    print(f"  scan took {time.time() - t0:.0f}s")
    http.post(f"/sessions/{sid}/reconstruct", json={}).raise_for_status()
    while True:
        st = http.get(f"/sessions/{sid}").json()
        job = st.get("job") or {}
        print(f"\r{st['state']} {job.get('stage', '')} {job.get('progress', 0) * 100:.0f}%   ", end="", flush=True)
        if st["state"] in ("done", "failed"):
            break
        time.sleep(2)
    print()
    print(job.get("result") or job)
    arm.cmd("HOME")


if __name__ == "__main__":
    main()
