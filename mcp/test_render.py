#!/usr/bin/env python3
"""
End-to-end proof for the MOTIQ file-based render lane (the render
doctrine: no screen recording — motion file in, polish, deterministic
frame-stepped render at 90/120 fps).

Speaks raw JSON-RPC 2.0 to a freshly spawned server.py:

    initialize -> tools/list (assert the render-lane tools exist)
    -> build the SPARK project in the control page
       (word SPARK, glass bg 2-4s, L-path motion 0-2s, bounce clip 0-2s,
        duration 5s)
    -> motiq_export_project        -> test-project.motiq.json
    -> motiq_render_file @120fps   -> test-render-120.mp4 (+ frames A)
    -> motiq_render      @120fps   -> test-render-120b.mp4 (+ frames B)
       (current-state path; must produce IDENTICAL frames — this is the
        determinism double-render check, across both entry points)
    -> motiq_render_file @90fps    -> test-render-90.mp4
    -> frame checks: sha256 of sampled frames A vs B; PSNR between
       consecutive frames mid-bounce (motion must be alive); probe
       displacement at the FX-clip midpoint
    -> ffprobe both MP4s (codec, 1280x720, fps, frame count, duration)

Artefacts: test-project.motiq.json, test-render-120.mp4,
test-render-90.mp4, test-mid-effect.png (frame at t=0.6s — bounce
mid-flight, word on the path), test-render-report.json (polish summary,
probe numbers, hashes, timings). Exit 0 only if every check passes.
"""

import hashlib
import json
import os
import queue
import re
import shutil
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "server.py")
PROJECT = os.path.join(HERE, "test-project.motiq.json")
OUT120 = os.path.join(HERE, "test-render-120.mp4")
OUT120B = os.path.join(HERE, "test-render-120b.mp4")
OUT90 = os.path.join(HERE, "test-render-90.mp4")
MIDSHOT = os.path.join(HERE, "test-mid-effect.png")
REPORT = os.path.join(HERE, "test-render-report.json")
FRAMES_A = os.path.join(HERE, ".render-test", "frames-120")
FRAMES_B = os.path.join(HERE, ".render-test", "frames-120b")

steps = []
report = {}


def check(name, ok, detail=""):
    steps.append({"step": name, "pass": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name
          + (" — " + detail if detail else ""), flush=True)
    return bool(ok)


class Rpc:
    def __init__(self, proc):
        self.proc = proc
        self.q = queue.Queue()
        self.next_id = 0
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        for line in self.proc.stdout:
            line = line.strip()
            if line:
                try:
                    self.q.put(json.loads(line))
                except json.JSONDecodeError:
                    pass

    def request(self, method, params=None, timeout=120):
        self.next_id += 1
        req = {"jsonrpc": "2.0", "id": self.next_id, "method": method}
        if params is not None:
            req["params"] = params
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                msg = self.q.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                break
            if msg.get("id") == self.next_id:
                return msg
        raise TimeoutError("no response to %s within %ss"
                           % (method, timeout))

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def call(self, tool, arguments=None, timeout=120):
        resp = self.request("tools/call",
                            {"name": tool, "arguments": arguments or {}},
                            timeout=timeout)
        result = resp.get("result") or {}
        text = ""
        if result.get("content"):
            text = result["content"][0].get("text", "")
        try:
            value = json.loads(text)
        except (json.JSONDecodeError, TypeError):
            value = text
        return result.get("isError", False), value


def l_path_points():
    pts = []
    for i in range(5):          # (0.5, 0.35) -> (0.5, 0.75)
        pts.append({"t": i * 0.25, "x": 0.5, "y": 0.35 + 0.10 * i})
    for i in range(1, 5):       # (0.5, 0.75) -> (0.82, 0.75)
        pts.append({"t": 1.0 + i * 0.25, "x": 0.5 + 0.08 * i, "y": 0.75})
    return pts


def sha256(path):
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def psnr(pa, pb):
    """Mean PSNR (dB) between two PNGs; inf when identical."""
    out = subprocess.run(
        ["ffmpeg", "-i", pa, "-i", pb, "-lavfi", "psnr", "-f", "null", "-"],
        capture_output=True, text=True)
    m = re.findall(r"average:([0-9.]+|inf)", out.stderr)
    return float(m[-1]) if m and m[-1] != "inf" else float("inf")


def ffprobe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames", "-select_streams",
         "v:0", "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,nb_read_frames",
         "-show_entries", "format=duration,size", "-of", "json", path],
        capture_output=True, text=True)
    return json.loads(out.stdout or "{}")


def frame_files(d):
    return sorted(f for f in os.listdir(d) if f.endswith(".png"))


def main():
    for d in (FRAMES_A, FRAMES_B):
        shutil.rmtree(d, ignore_errors=True)
    proc = subprocess.Popen(
        [sys.executable, SERVER],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, bufsize=1)
    rpc = Rpc(proc)
    ok = True
    try:
        resp = rpc.request("initialize", {
            "protocolVersion": "2024-11-05", "capabilities": {},
            "clientInfo": {"name": "motiq-render-test", "version": "1.0"}})
        ok &= check("initialize",
                    (resp.get("result") or {}).get("serverInfo", {})
                    .get("name") == "motiq-mcp")
        rpc.notify("notifications/initialized")

        resp = rpc.request("tools/list")
        names = [t["name"]
                 for t in (resp.get("result") or {}).get("tools", [])]
        report["toolCount"] = len(names)
        ok &= check("tools/list: render-lane tools present",
                    all(n in names for n in
                        ("motiq_export_project", "motiq_render",
                         "motiq_render_file", "motiq_render_preview")),
                    "%d tools" % len(names))

        # -- build SPARK --------------------------------------------------
        err, v = rpc.call("motiq_open", timeout=90)
        ok &= check("motiq_open", not err and v.get("open") is True)
        rpc.call("motiq_set_duration", {"seconds": 5})
        rpc.call("motiq_set_word", {"text": "SPARK"})
        rpc.call("motiq_set_background",
                 {"spec": {"kind": "glass"}, "range": {"a": 2, "b": 4}})
        rpc.call("motiq_record_path",
                 {"points": l_path_points(), "range": {"a": 0, "b": 2}})
        rpc.call("motiq_add_effect_clip",
                 {"name": "bounce", "range": {"a": 0, "b": 2}})

        # -- export the motion file ----------------------------------------
        err, v = rpc.call("motiq_export_project", {"path": PROJECT})
        ok &= check("motiq_export_project",
                    not err and os.path.isfile(PROJECT),
                    json.dumps(v)[:160])
        with open(PROJECT) as fh:
            motion_file = json.load(fh)
        ok &= check("motion file holds glass + motion + bounce",
                    any(s.get("kind") == "glass"
                        for s in motion_file.get("bg", []))
                    and len(motion_file.get("motion", [])) == 1
                    and any(c.get("name") == "bounce"
                            for c in motion_file.get("fx", []))
                    and motion_file.get("duration") == 5)

        # -- render @120 from the file --------------------------------------
        t0 = time.time()
        err, r120 = rpc.call("motiq_render_file", {
            "path": PROJECT, "output": OUT120, "fps": 120,
            "keep_frames_dir": FRAMES_A}, timeout=2400)
        wall120 = time.time() - t0
        ok &= check("motiq_render_file @120fps", not err
                    and isinstance(r120, dict)
                    and r120.get("method") == "deterministic-frame-step",
                    "wall %.1fs" % wall120)
        if isinstance(r120, dict):
            report["render120"] = r120
            pol = (r120.get("polish") or {}).get("motionClips") or []
            ok &= check("polish: clip polished, deviation within budget",
                        len(pol) == 1
                        and pol[0].get("maxDeviationPx", 999) <= 102.4
                        and pol[0].get("polishedPoints", 0) > 100,
                        json.dumps(pol)[:220])
            ok &= check("polish: overshoot applied (open path)",
                        pol and pol[0].get("overshootPx", 0) > 0,
                        "overshoot=%s settle=%s cornerRatio=%s" % (
                            pol[0].get("overshootPx") if pol else None,
                            pol[0].get("settleSec") if pol else None,
                            pol[0].get("cornerSpeedRatio") if pol else None))
            fxm = (r120.get("probes") or {}).get("fxMid") or {}
            ok &= check("probe: word displaced at FX midpoint (t=1.0s)",
                        fxm.get("displacementPx", 0) > 50,
                        "displacement=%spx at frame %s"
                        % (fxm.get("displacementPx"), fxm.get("frame")))
            ok &= check("render: no virtual-clock callback errors",
                        r120.get("vclockErrors") == [],
                        json.dumps(r120.get("vclockErrors"))[:200])
            ver = r120.get("verified") or {}
            ok &= check("render: ffprobe frames = 600 ±2, 1280x720, h264",
                        ver.get("framesWithinTolerance") is True
                        and ver.get("codec") == "h264"
                        and r120.get("width") == 1280
                        and r120.get("height") == 720,
                        json.dumps(ver))

        # -- render @120 again via the current-state path -------------------
        t0 = time.time()
        err, r120b = rpc.call("motiq_render", {
            "output": OUT120B, "fps": 120,
            "keep_frames_dir": FRAMES_B}, timeout=2400)
        wall120b = time.time() - t0
        ok &= check("motiq_render @120fps (current state)", not err
                    and isinstance(r120b, dict),
                    "wall %.1fs" % wall120b)

        # -- determinism: identical frames across both renders --------------
        fa, fb = frame_files(FRAMES_A), frame_files(FRAMES_B)
        ok &= check("determinism: same frame count",
                    len(fa) == len(fb) == 600,
                    "A=%d B=%d" % (len(fa), len(fb)))
        hashes = {}
        same = True
        for idx in (0, 72, 150, 300, 450, 599):
            ha = sha256(os.path.join(FRAMES_A, fa[idx]))
            hb = sha256(os.path.join(FRAMES_B, fb[idx]))
            hashes[idx] = {"a": ha[:16], "b": hb[:16], "same": ha == hb}
            same &= ha == hb
        report["determinismHashes"] = hashes
        ok &= check("determinism: sampled frames byte-identical "
                    "(incl. t=2.5s inside the glass segment)", same,
                    json.dumps(hashes))

        # -- aliveness: consecutive frames mid-bounce must differ -----------
        alive = []
        for i in range(72, 76):     # t = 0.600..0.633s at 120fps
            alive.append(psnr(os.path.join(FRAMES_A, fa[i]),
                              os.path.join(FRAMES_A, fa[i + 1])))
        report["midBouncePsnr"] = alive
        ok &= check("aliveness: 5 consecutive mid-bounce frames differ",
                    all(p < 55 for p in alive),
                    "PSNRs=%s" % [round(p, 1) for p in alive])

        # mid-effect screenshot: t=0.6s, bounce mid-flight on the path
        shutil.copyfile(os.path.join(FRAMES_A, fa[72]), MIDSHOT)
        ok &= check("mid-effect screenshot saved (t=0.6s)",
                    os.path.getsize(MIDSHOT) > 5000, MIDSHOT)

        # -- render @90 from the file ----------------------------------------
        t0 = time.time()
        err, r90 = rpc.call("motiq_render_file", {
            "path": PROJECT, "output": OUT90, "fps": 90}, timeout=2400)
        wall90 = time.time() - t0
        ok &= check("motiq_render_file @90fps", not err
                    and isinstance(r90, dict)
                    and (r90.get("verified") or {})
                    .get("framesWithinTolerance") is True,
                    "wall %.1fs, frames=%s"
                    % (wall90, (r90.get("verified") or {})
                       .get("framesRead")))
        if isinstance(r90, dict):
            report["render90"] = r90

        # -- ffprobe both deliverables ---------------------------------------
        for label, path, want_fps, want_frames in (
                ("120", OUT120, "120/1", 600), ("90", OUT90, "90/1", 450)):
            probe = ffprobe(path)
            st = (probe.get("streams") or [{}])[0]
            fm = probe.get("format") or {}
            got = int(st.get("nb_read_frames") or 0)
            ok &= check("ffprobe %sfps file" % label,
                        st.get("codec_name") == "h264"
                        and st.get("width") == 1280
                        and st.get("height") == 720
                        and st.get("avg_frame_rate") == want_fps
                        and abs(got - want_frames) <= 2
                        and abs(float(fm.get("duration") or 0) - 5.0) < 0.1,
                        "fps=%s frames=%d dur=%ss size=%s" % (
                            st.get("avg_frame_rate"), got,
                            fm.get("duration"), fm.get("size")))

        report["wallSeconds"] = {"render120": round(wall120, 1),
                                 "render120b": round(wall120b, 1),
                                 "render90": round(wall90, 1)}
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        report["serverStderrTail"] = (proc.stderr.read() or "")[-2000:]
        shutil.rmtree(os.path.join(HERE, ".render-test"),
                      ignore_errors=True)

    report["steps"] = steps
    with open(REPORT, "w") as fh:
        json.dump(report, fh, indent=2)
    print("\n%d/%d checks passed" % (sum(1 for s in steps if s["pass"]),
                                     len(steps)))
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
