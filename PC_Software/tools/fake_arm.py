"""Fake 3D-Me arm: speaks the firmware protocol on TCP so the phone app and server
can be tested without hardware.

    python tools/fake_arm.py --port 2323

Point the app's arm address at <this PC's IP>:2323. Moves take realistic time.
"""
import argparse
import asyncio
import time

SPEED = 30.0     # deg/s, same default as the firmware


class Arm:
    def __init__(self):
        self.az = self.pol = 0.0
        self.t_az = self.t_pol = 0.0
        self.ref = "NO"
        self.t0 = 0.0
        self.dur = 0.0
        self.s_az = self.s_pol = 0.0

    def pos(self):
        if self.moving():
            f = (time.time() - self.t0) / self.dur
            return self.s_az + (self.t_az - self.s_az) * f, self.s_pol + (self.t_pol - self.s_pol) * f
        return self.t_az, self.t_pol

    def moving(self):
        return time.time() - self.t0 < self.dur

    def move(self, a, p):
        self.s_az, self.s_pol = self.pos()
        self.t_az, self.t_pol = a, p
        self.dur = max(abs(a - self.s_az), abs(p - self.s_pol)) / SPEED + 0.2
        self.t0 = time.time()

    def fmt(self):
        a, p = self.pos()
        return f"az={a:.3f} pol={p:.3f}"


arm = Arm()


async def handle(reader, writer):
    writer.write(b"OK 3D-Me arm fw=fake\n")
    while True:
        line = await reader.readline()
        if not line:
            break
        parts = line.decode().strip().split()
        if not parts:
            continue
        cmd, args = parts[0].upper(), parts[1:]
        if cmd == "PING":
            r = "OK PONG"
        elif cmd == "STATUS":
            r = f"OK state={'MOVING' if arm.moving() else 'IDLE'} ref={arm.ref} {arm.fmt()} tmc=OK mode=STA"
        elif cmd == "POS":
            r = "OK " + arm.fmt()
        elif cmd in ("MOVE", "MOVR", "HOME", "JOG"):
            if arm.moving():
                r = "ERR BUSY"
            elif arm.ref == "NO" and cmd != "JOG":
                r = "ERR NOT_REFERENCED jog to the zero pose, then send ZERO"
            else:
                a, p = arm.pos()
                if cmd == "MOVE":
                    a, p = float(args[0]), float(args[1])
                elif cmd == "MOVR":
                    a, p = a + float(args[0]), p + float(args[1])
                elif cmd == "HOME":
                    a, p = 0.0, 0.0
                else:
                    if args[0].upper() == "AZ":
                        a += float(args[1])
                    else:
                        p += float(args[1])
                arm.move(a, p)
                r = "OK"
        elif cmd == "WAIT":
            while arm.moving():
                await asyncio.sleep(0.02)
            r = "OK " + arm.fmt()
        elif cmd in ("ZERO", "CALIBRATE"):
            a = float(args[0]) if args else 0.0
            p = float(args[1]) if len(args) > 1 else 0.0
            arm.t_az, arm.t_pol, arm.dur, arm.ref = a, p, 0, "YES"
            r = "OK " + arm.fmt()
        elif cmd in ("STOP", "ESTOP", "RELEASE", "ENABLE", "LED", "SET"):
            if cmd == "RELEASE":
                arm.ref = "NO"
            r = "OK"
        elif cmd == "VERSION":
            r = "OK fw=fake board=sim"
        else:
            r = f"ERR UNKNOWN {cmd}"
        print(f"> {' '.join(parts)}\n< {r}")
        writer.write((r + "\n").encode())
        await writer.drain()


async def main(port):
    srv = await asyncio.start_server(handle, "0.0.0.0", port)
    print(f"fake arm listening on :{port}")
    async with srv:
        await srv.serve_forever()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=2323)
    ap.add_argument("--referenced", action="store_true", help="start as if ZERO was sent")
    ap.add_argument("--speed", type=float, default=30.0, help="deg/s")
    a = ap.parse_args()
    SPEED = a.speed
    if a.referenced:
        arm.ref = "YES"
    asyncio.run(main(a.port))
