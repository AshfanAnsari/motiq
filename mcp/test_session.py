#!/usr/bin/env python3
"""
End-to-end proof for the MOTIQ MCP server.

Spawns server.py as a subprocess and speaks raw JSON-RPC 2.0 (newline-
delimited) over its stdin/stdout:

    initialize -> tools/list -> motiq_open -> motiq_set_word("SPARK")
    -> glass background 2-4s -> L-shaped motion path 0-2s
    -> bounce FX clip 0-2s -> motiq_get_state (assert all three clips)
    -> motiq_play -> wait ~1.2s -> motiq_screenshot
    -> motiq_set_duration(4) (page clamps to 5) -> motiq_render

Writes test-transcript.json next to this file, test-shot.png and
test-render.mp4, and ffprobes the render. Exit code 0 only if every
step passes.
"""

import json
import os
import queue
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
SERVER = os.path.join(HERE, "server.py")
SHOT = os.path.join(HERE, "test-shot.png")
RENDER = os.path.join(HERE, "test-render.mp4")
TRANSCRIPT = os.path.join(HERE, "test-transcript.json")

transcript = []
steps = []


def record(kind, payload):
    text = json.dumps(payload, default=str)
    if len(text) > 6000:
        transcript.append({"kind": kind,
                           "payload": text[:6000] + "…[truncated]"})
    else:
        transcript.append({"kind": kind, "payload": payload})


def check(name, ok, detail=""):
    steps.append({"step": name, "pass": bool(ok), "detail": detail})
    print(("PASS " if ok else "FAIL ") + name + (" — " + detail if detail
                                                 else ""), flush=True)
    return ok


class Rpc:
    def __init__(self, proc):
        self.proc = proc
        self.q = queue.Queue()
        self.next_id = 0
        self.reader = threading.Thread(target=self._pump, daemon=True)
        self.reader.start()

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
        record("request", req)
        self.proc.stdin.write(json.dumps(req) + "\n")
        self.proc.stdin.flush()
        deadline = time.time() + timeout
        while time.time() < deadline:
            try:
                msg = self.q.get(timeout=max(0.1, deadline - time.time()))
            except queue.Empty:
                break
            if msg.get("id") == self.next_id:
                record("response", msg)
                return msg
        raise TimeoutError("no response to %s within %ss" % (method, timeout))

    def notify(self, method, params=None):
        msg = {"jsonrpc": "2.0", "method": method}
        if params is not None:
            msg["params"] = params
        record("notification", msg)
        self.proc.stdin.write(json.dumps(msg) + "\n")
        self.proc.stdin.flush()

    def call(self, tool, arguments=None, timeout=120):
        resp = self.request(
            "tools/call",
            {"name": tool, "arguments": arguments or {}},
            timeout=timeout,
        )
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
    """An L: down the middle, then right along the bottom. t: 0 -> 2s."""
    pts = []
    for i in range(5):          # (0.5, 0.35) -> (0.5, 0.75)
        t = i * 0.25
        pts.append({"t": t, "x": 0.5, "y": 0.35 + 0.10 * i})
    for i in range(1, 5):       # (0.5, 0.75) -> (0.82, 0.75)
        t = 1.0 + i * 0.25
        pts.append({"t": t, "x": 0.5 + 0.08 * i, "y": 0.75})
    return pts


def main():
    proc = subprocess.Popen(
        [sys.executable, SERVER],
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
        stderr=subprocess.PIPE, text=True, bufsize=1,
    )
    rpc = Rpc(proc)
    all_ok = True
    try:
        # -- handshake ------------------------------------------------------
        resp = rpc.request("initialize", {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "motiq-test", "version": "1.0.0"},
        })
        result = resp.get("result") or {}
        all_ok &= check(
            "initialize",
            result.get("serverInfo", {}).get("name") == "motiq-mcp",
            json.dumps(result.get("serverInfo")))
        rpc.notify("notifications/initialized")

        resp = rpc.request("ping")
        all_ok &= check("ping", resp.get("result") == {})

        # -- tools/list -------------------------------------------------------
        resp = rpc.request("tools/list")
        tools = (resp.get("result") or {}).get("tools", [])
        names = [t["name"] for t in tools]
        record("tool_names", names)
        all_ok &= check("tools/list >= 18 tools", len(tools) >= 18,
                        "%d tools" % len(tools))

        # -- open + drive the page ---------------------------------------------
        err, value = rpc.call("motiq_open", timeout=90)
        all_ok &= check("motiq_open", not err and value.get("open") is True,
                        json.dumps(value)[:200])

        err, value = rpc.call("motiq_set_word", {"text": "SPARK"})
        all_ok &= check("motiq_set_word", not err
                        and value.get("word") == "SPARK",
                        json.dumps(value))

        err, value = rpc.call("motiq_set_background", {
            "spec": {"kind": "glass"}, "range": {"a": 2, "b": 4}})
        all_ok &= check("motiq_set_background glass 2-4s", not err,
                        json.dumps(value)[:200])

        err, value = rpc.call("motiq_record_path", {
            "points": l_path_points(), "range": {"a": 0, "b": 2}})
        all_ok &= check("motiq_record_path L-path 0-2s", not err,
                        json.dumps(value)[:200])

        err, value = rpc.call("motiq_add_effect_clip", {
            "name": "bounce", "range": {"a": 0, "b": 2}})
        all_ok &= check("motiq_add_effect_clip bounce 0-2s", not err,
                        json.dumps(value)[:200])

        # -- state assertions ----------------------------------------------------
        err, state = rpc.call("motiq_get_state")
        bg_ok = any(s.get("kind") == "glass" and s.get("a") == 2
                    and s.get("b") == 4 for s in state.get("bg", []))
        mo_ok = any(c.get("a") == 0 and c.get("b") == 2
                    and len(c.get("points", [])) >= 5
                    for c in state.get("motion", []))
        fx_ok = any(c.get("name") == "bounce" and c.get("a") == 0
                    and c.get("b") == 2 for c in state.get("fx", []))
        all_ok &= check("get_state: glass segment present", not err and bg_ok,
                        json.dumps(state.get("bg")))
        all_ok &= check("get_state: motion clip present", mo_ok,
                        "%d motion clip(s)" % len(state.get("motion", [])))
        all_ok &= check("get_state: fx clip present", fx_ok,
                        json.dumps(state.get("fx")))

        # -- playback + screenshot ------------------------------------------------
        err, value = rpc.call("motiq_play")
        all_ok &= check("motiq_play", not err
                        and value.get("playing") is True, json.dumps(value))
        time.sleep(1.2)
        err, value = rpc.call("motiq_screenshot", {"path": SHOT})
        shot_ok = (not err and os.path.isfile(SHOT)
                   and os.path.getsize(SHOT) > 1000)
        all_ok &= check("motiq_screenshot", shot_ok, json.dumps(value))
        err, value = rpc.call("motiq_pause")
        all_ok &= check("motiq_pause", not err, json.dumps(value))

        # -- shorten + render ------------------------------------------------------
        # API.md: setDuration clamps to 5-30, so asking for 4 must yield 5.
        err, value = rpc.call("motiq_set_duration", {"seconds": 4})
        clamped = value.get("duration") == 5
        all_ok &= check("motiq_set_duration(4) clamps to 5 (API.md)",
                        not err and clamped, json.dumps(value)[:200])

        # motiq_render is the deterministic file-based lane now
        # (polish + virtual-clock frame stepping at 120 fps): a 5 s
        # timeline takes ~5.5 min on this VM, so allow generously.
        err, value = rpc.call("motiq_render", {"output": RENDER},
                              timeout=1500)
        render_ok = (not err and os.path.isfile(RENDER)
                     and os.path.getsize(RENDER) > 10000)
        all_ok &= check("motiq_render", render_ok, json.dumps(value)[:400])
        if isinstance(value, dict):
            record("render_result", value)

        # -- ffprobe the render ------------------------------------------------------
        probe = {}
        if os.path.isfile(RENDER):
            out = subprocess.run(
                ["ffprobe", "-v", "error", "-select_streams", "v:0",
                 "-show_entries",
                 "stream=codec_name,width,height,avg_frame_rate,nb_frames",
                 "-show_entries", "format=duration,size",
                 "-of", "json", RENDER],
                capture_output=True, text=True)
            probe = json.loads(out.stdout or "{}")
        record("ffprobe", probe)
        stream = (probe.get("streams") or [{}])[0]
        fmt = probe.get("format") or {}
        probe_ok = (stream.get("codec_name") == "h264"
                    and float(fmt.get("duration") or 0) > 1)
        all_ok &= check(
            "ffprobe render (h264, duration>1s)", probe_ok,
            "codec=%s %sx%s fps=%s frames=%s duration=%ss size=%s" % (
                stream.get("codec_name"), stream.get("width"),
                stream.get("height"), stream.get("avg_frame_rate"),
                stream.get("nb_frames"), fmt.get("duration"),
                fmt.get("size")))

        err, value = rpc.call("motiq_stop")
        all_ok &= check("motiq_stop", not err, json.dumps(value))
    finally:
        try:
            proc.stdin.close()
        except Exception:
            pass
        try:
            proc.wait(timeout=30)
        except subprocess.TimeoutExpired:
            proc.kill()
        stderr = proc.stderr.read() if proc.stderr else ""
        record("server_stderr_tail", stderr[-3000:])

    with open(TRANSCRIPT, "w") as fh:
        json.dump({"steps": steps, "transcript": transcript}, fh, indent=2)
    print("\n%d/%d steps passed" % (sum(1 for s in steps if s["pass"]),
                                    len(steps)))
    return 0 if all_ok else 1


if __name__ == "__main__":
    sys.exit(main())
