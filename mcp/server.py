#!/usr/bin/env python3
"""
MOTIQ MCP server — control layer for the MOTIQ motion playground.

Speaks MCP (Model Context Protocol) as newline-delimited JSON-RPC 2.0 over
stdio. The protocol layer is hand-rolled on the Python standard library only;
the page is driven through ONE persistent Playwright (Chromium) session that
calls the page's own control API, `window.__motiq` (see ../API.md).

Start it:
    python3 server.py

Rendering doctrine (user, 2026-11-15): NO screen recording. The project
state JSON is the MOTION FILE. `motiq_render` / `motiq_render_file` polish
it (motiq_polish.py — smoothing, curvature velocity shaping, overshoot +
settle) and render it DETERMINISTICALLY: a virtual clock drives the
page's rAF / performance.now / Date.now, one frame per exact timeline
instant t = i/fps at 90 or 120 fps, cropped to the 1280x720 stage. The
old real-time screencast survives only as `motiq_render_preview`,
clearly labelled a preview.

All diagnostics go to stderr — stdout carries protocol messages only.
"""

import base64
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

HERE = os.path.dirname(os.path.abspath(__file__))
PAGE_DIR = os.path.dirname(HERE)  # the motion-playground folder (index.html)
# Speed wave: reusable-component + scene-template libraries, in the
# fonts/ + audio/ asset pattern (plain folders beside index.html).
COMPONENTS_DIR = os.path.join(PAGE_DIR, "components")
TEMPLATES_DIR = os.path.join(PAGE_DIR, "templates")
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from motiq_polish import polish_state  # noqa: E402
import timing_import  # noqa: E402
import audio_analysis  # noqa: E402

SERVER_NAME = "motiq-mcp"
SERVER_VERSION = "1.6.0"
DEFAULT_PROTOCOL = "2024-11-05"

VIEWPORT = {"width": 1280, "height": 800}
BROWSER_ARGS = [
    "--enable-unsafe-swiftshader",  # software WebGL/rendering on this VM
    "--no-sandbox",
    "--disable-dev-shm-usage",
    "--mute-audio",
]


def log(*args):
    print("[motiq-mcp]", *args, file=sys.stderr, flush=True)


# --------------------------------------------------------------------------
# Page driver: one persistent browser + page for the whole server lifetime.
# --------------------------------------------------------------------------

class MotiqDriver:
    def __init__(self):
        self._pw = None
        self._browser = None
        self.page = None
        self._httpd = None
        self.port = None

    # -- local static server for the playground folder --------------------
    def _ensure_http(self):
        if self._httpd is not None:
            return
        handler = partial(_QuietHandler, directory=PAGE_DIR)
        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        self.port = self._httpd.server_address[1]
        t = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        t.start()
        log("serving", PAGE_DIR, "on http://127.0.0.1:%d" % self.port)

    @property
    def is_open(self):
        return self.page is not None and not self.page.is_closed()

    # -- lifecycle ---------------------------------------------------------
    def _ensure_browser(self):
        from playwright.sync_api import sync_playwright

        if self._pw is None:
            self._pw = sync_playwright().start()
        if self._browser is None or not self._browser.is_connected():
            self._browser = self._pw.chromium.launch(
                headless=True, args=BROWSER_ARGS
            )

    def open(self, url=None, reload=False):
        self._ensure_http()
        if url is None:
            url = "http://127.0.0.1:%d/index.html" % self.port
        if self.is_open:
            if reload:
                self.page.reload(wait_until="load")
                self._assert_motiq()
            return self.status()
        self._ensure_browser()
        context = self._browser.new_context(viewport=VIEWPORT)
        self.page = context.new_page()
        self.page.goto(url, wait_until="load", timeout=30000)
        self._assert_motiq()
        return self.status()

    def _assert_motiq(self):
        title = self.page.title()
        if "MOTIQ" not in title:
            raise RuntimeError(
                "page title %r does not look like MOTIQ — refusing to drive it"
                % title
            )
        self.page.wait_for_function("() => !!window.__motiq", timeout=15000)

    def close(self):
        if self.page is not None:
            try:
                self.page.context.close()
            except Exception:
                pass
            self.page = None
        if self._browser is not None:
            try:
                self._browser.close()
            except Exception:
                pass
            self._browser = None
        if self._pw is not None:
            try:
                self._pw.stop()
            except Exception:
                pass
            self._pw = None

    # -- API bridge ---------------------------------------------------------
    def _require_open(self):
        if not self.is_open:
            raise RuntimeError("MOTIQ page is not open — call motiq_open first")

    def api(self, name, *args):
        """Call window.__motiq.<name>(*args) and return its return value."""
        self._require_open()
        return self.page.evaluate(
            "([n, a]) => {"
            "  const f = window.__motiq[n];"
            "  if (typeof f !== 'function')"
            "    throw new Error('window.__motiq.' + n + ' is not a function');"
            "  return f(...a);"
            "}",
            [name, list(args)],
        )

    def get_state(self):
        return self.api("getState")

    def status(self):
        if not self.is_open:
            return {"open": False}
        state = self.get_state()
        return {
            "open": True,
            "url": self.page.url,
            "title": self.page.title(),
            "word": state.get("word"),
            "theme": state.get("theme"),
            "type": state.get("type"),
            "duration": state.get("duration"),
            "selection": state.get("selection"),
            "clips": {
                "bg": len(state.get("bg", [])),
                "motion": len(state.get("motion", [])),
                "fx": len(state.get("fx", [])),
                "words": len(state.get("words", [])),
                "elements": len(state.get("elements", [])),
            },
            "playing": self.api("isPlaying"),
            "time": self.api("getTime"),
        }

    # -- screenshot ----------------------------------------------------------
    def screenshot(self, path, full=False):
        self._require_open()
        path = os.path.abspath(path)
        os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
        if full:
            self.page.screenshot(path=path)
        else:
            self.page.locator("#frame").screenshot(path=path)
        return {"path": path, "bytes": os.path.getsize(path), "fullPage": full}

    # -- render (PREVIEW only — real-time screencast) -------------------------
    def _frame_rect(self):
        return self.page.evaluate(
            "() => { const r = document.getElementById('frame')"
            ".getBoundingClientRect();"
            " return {x: r.x, y: r.y, width: r.width, height: r.height}; }"
        )

    def render_preview(self, output, fps_cap=30):
        """PREVIEW ONLY: play the timeline in real time and screencast it.

        This is the old capture path, kept solely as a quick preview. It
        is NOT the deliverable renderer — on this VM it captures whatever
        rate software rendering sustains (~25 fps) and its timing is
        real-time, not frame-exact. Use motiq_render / motiq_render_file
        for real renders (file-based, polished, deterministic, 90/120
        fps). Never present a preview file as a finished render.

        Primary path: CDP Page screencast of the viewport while the page
        plays in real time, cropped to the stage frame (#frame).
        Fallback (if screencast yields <2 frames): seek-stepped screenshots
        of the stage at 10 fps — backgrounds/motion/elements are exact, but
        FX clips are shown at rest because they only animate during playback.
        """
        self._require_open()
        output = os.path.abspath(output)
        os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
        state = self.get_state()
        duration = float(state.get("duration") or 10)

        self.api("stop")
        self.api("seek", 0)
        rect = self._frame_rect()

        frames = []          # list[bytes] PNG, in arrival order
        lock = threading.Lock()
        session = None
        method = "cdp-screencast"
        try:
            session = self.page.context.new_cdp_session(self.page)

            def on_frame(params):
                try:
                    data = base64.b64decode(params["data"])
                    with lock:
                        frames.append(data)
                    session.send(
                        "Page.screencastFrameAck",
                        {"sessionId": params["sessionId"]},
                    )
                except Exception as exc:  # never kill the ack loop silently
                    log("screencast frame error:", exc)

            session.on("Page.screencastFrame", on_frame)
            session.send(
                "Page.startScreencast",
                {
                    "format": "png",
                    "maxWidth": VIEWPORT["width"],
                    "maxHeight": VIEWPORT["height"],
                    "everyNthFrame": 1,
                },
            )
            self.api("play")
            self.page.wait_for_timeout(int(duration * 1000) + 600)
            try:
                session.send("Page.stopScreencast")
            except Exception:
                pass
        except Exception as exc:
            log("screencast path failed, falling back:", exc)
            frames = []
        finally:
            try:
                self.api("stop")
            except Exception:
                pass

        if len(frames) < 2:
            method = "seek-step-fallback"
            frames = self._render_fallback(duration)

        if len(frames) < 2:
            raise RuntimeError("render captured fewer than 2 frames")

        fps_used = round(len(frames) / duration, 3)
        info = self._encode(frames, rect, fps_used, output)
        info.update(
            {
                "output": output,
                "frames": len(frames),
                "duration": duration,
                "fpsUsed": fps_used,
                "method": method,
                "note": (
                    "Frames are the browser's real playback frames on this "
                    "VM (software rendering); fpsUsed = frames/duration, so "
                    "the MP4 plays in real time even when the VM renders "
                    "below the requested fps."
                    if method == "cdp-screencast"
                    else "Fallback seek-stepped capture: FX clips do not "
                    "animate in this mode (they only fire during playback)."
                ),
            }
        )
        return info

    def _render_fallback(self, duration, step_fps=10):
        frames = []
        steps = max(2, int(duration * step_fps))
        for i in range(steps):
            t = duration * i / steps
            self.api("seek", t)
            self.page.wait_for_timeout(30)
            frames.append(self.page.locator("#frame").screenshot())
        self.api("seek", 0)
        return frames

    def _encode(self, frames, rect, fps, output):
        # Even, positive crop geometry for yuv420p.
        x = max(0, int(rect["x"]) // 2 * 2)
        y = max(0, int(rect["y"]) // 2 * 2)
        w = max(2, int(rect["width"]) // 2 * 2)
        h = max(2, int(rect["height"]) // 2 * 2)
        tmp = tempfile.mkdtemp(prefix="motiq-render-")
        try:
            for i, data in enumerate(frames):
                with open(os.path.join(tmp, "frame_%05d.png" % i), "wb") as fh:
                    fh.write(data)
            cmd = [
                "ffmpeg", "-y",
                "-framerate", str(fps),
                "-i", os.path.join(tmp, "frame_%05d.png"),
                "-vf", "crop=%d:%d:%d:%d" % (w, h, x, y),
                "-c:v", "libx264", "-crf", "18",
                "-pix_fmt", "yuv420p",
                "-movflags", "+faststart",
                output,
            ]
            proc = subprocess.run(
                cmd, capture_output=True, text=True, timeout=600
            )
            if proc.returncode != 0:
                raise RuntimeError(
                    "ffmpeg failed: " + proc.stderr.strip().splitlines()[-1]
                    if proc.stderr.strip()
                    else "ffmpeg failed"
                )
            return {"width": w, "height": h, "bytes": os.path.getsize(output)}
        finally:
            for name in os.listdir(tmp):
                try:
                    os.remove(os.path.join(tmp, name))
                except OSError:
                    pass
            try:
                os.rmdir(tmp)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Deterministic renderer (the real render lane)
#
# A fresh page is created with VCLOCK_JS installed via add_init_script, so
# it runs BEFORE any page script (including GSAP). The script replaces
# requestAnimationFrame with a manual queue, performance.now with a
# virtual counter, Date.now with epoch+virtual, and Math.random with a
# seeded PRNG (several effects draw random values). The renderer then
# steps the clock by exactly 1/fps per output frame and screenshots the
# stage frame after each step: frame i IS timeline t = i/fps, for both
# the playback engine and every GSAP tween. CSS animations (the glass
# gradient's bgPan) run on the compositor's clock, so they are paused
# and their currentTime is set explicitly each frame.
# ---------------------------------------------------------------------------

VCLOCK_JS = r"""
(() => {
  if (window.__vclock) return;
  var vnow = 0;
  var seq = 0;
  var queue = new Map();
  var epoch = Date.now();
  var errs = [];
  window.__vclock = {
    now: function () { return vnow; },
    step: function (dt) {
      vnow += dt;
      var cbs = Array.from(queue.values());
      queue.clear();
      for (var i = 0; i < cbs.length; i++) {
        try { cbs[i](vnow); }
        catch (e) { errs.push(String((e && e.message) || e)); }
      }
      return vnow;
    },
    pending: function () { return queue.size; },
    errors: function () { return errs.slice(); }
  };
  window.requestAnimationFrame = function (cb) {
    var id = ++seq; queue.set(id, cb); return id;
  };
  window.cancelAnimationFrame = function (id) { queue.delete(id); };
  try { window.performance.now = function () { return vnow; }; }
  catch (e) {}
  try {
    Object.defineProperty(window.performance, 'now', {
      value: function () { return vnow; },
      configurable: true, writable: true
    });
  } catch (e) {}
  Date.now = function () { return epoch + Math.floor(vnow); };
  var seed = 0x9E3779B9;
  Math.random = function () {
    seed ^= (seed << 13); seed >>>= 0;
    seed ^= (seed >>> 17);
    seed ^= (seed << 5); seed >>>= 0;
    return seed / 4294967296;
  };
})();
"""

RENDER_W = int(os.environ.get("MOTIQ_RENDER_W", "1280"))
RENDER_H = int(os.environ.get("MOTIQ_RENDER_H", "720"))
RENDER_FPS = (90, 120)


# ---------------------------------------------------------------------------
# Post finish (polish wave): the project-level post chain — colour
# grade, bloom, film grain — applied in the encode step. Filter
# strings are built ONLY from clamped floats; the project state is
# data, never filter text. Determinism: every filter used here is a
# pure function of the input frames (ffmpeg's temporal `noise`
# included — verified: two encodes of the same frames come out
# byte-identical), and the grain is a function of frame position, so
# the same motion file + same post always yields the same MP4.
# ---------------------------------------------------------------------------

def _clampf(v, a, b, default):
    try:
        v = float(v)
    except (TypeError, ValueError):
        return default
    return a if v < a else b if v > b else v


def _sanitize_post(post):
    """Mirror of the page's sanitizePost: the effective post chain
    (only the parts that change pixels), or None."""
    if not isinstance(post, dict):
        return None
    out = {}
    g = post.get("grade")
    if isinstance(g, dict):
        grade = {
            "exposure": _clampf(g.get("exposure"), -2, 2, 0.0),
            "contrast": _clampf(g.get("contrast"), 0.4, 2, 1.0),
            "saturation": _clampf(g.get("saturation"), 0, 3, 1.0),
            "warmth": _clampf(g.get("warmth"), -1, 1, 0.0),
        }
        if (grade["exposure"] or grade["contrast"] != 1
                or grade["saturation"] != 1 or grade["warmth"]):
            out["grade"] = grade
    bl = post.get("bloom")
    if isinstance(bl, dict):
        bloom = {
            "threshold": _clampf(bl.get("threshold"), 0, 1, 0.72),
            "strength": _clampf(bl.get("strength"), 0, 1.5, 0.6),
        }
        if bloom["strength"] > 0:
            out["bloom"] = bloom
    try:
        grain = int(round(float(post.get("grain") or 0)))
    except (TypeError, ValueError):
        grain = 0
    if grain > 0:
        out["grain"] = max(1, min(64, grain))
    return out or None


def _grade_filters(grade):
    parts = []
    if not grade:
        return parts
    if grade["exposure"]:
        parts.append("exposure=exposure=%.3f" % grade["exposure"])
    if grade["contrast"] != 1 or grade["saturation"] != 1:
        parts.append("eq=contrast=%.3f:saturation=%.3f"
                     % (grade["contrast"], grade["saturation"]))
    if grade["warmth"]:
        w = grade["warmth"]
        parts.append("colorbalance=rm=%.3f:bm=%.3f" % (w * 0.12, -w * 0.12))
    return parts


def _post_encode_args(post, base_vf):
    """ffmpeg filter arguments for the encode. `base_vf` is the
    pre-post chain (scale, or tmix/select/setpts/scale for motion
    blur) as a list of filter strings. Without bloom this stays a
    plain -vf chain — with no post at all it is byte-identical to the
    pre-polish-wave encode. Bloom needs a split/threshold/blur/blend
    graph, so it switches to -filter_complex."""
    grade = _grade_filters(post.get("grade")) if post else []
    grain = post.get("grain") if post else None
    bloom = post.get("bloom") if post else None
    if not bloom:
        vf = list(base_vf) + grade
        if grain:
            vf.append("noise=alls=%d:allf=t" % grain)
        return ["-vf", ",".join(vf)]
    thr = int(round(bloom["threshold"] * 255))
    sigma = 8 + bloom["strength"] * 18
    lut = ("lutrgb=r='if(gt(val,%d),val,0)':g='if(gt(val,%d),val,0)'"
           ":b='if(gt(val,%d),val,0)'" % (thr, thr, thr))
    # The blend MUST run in RGB: if the graph negotiates YUV for it
    # (which it does whenever the grade's eq has run), `blend` screen-
    # blends the chroma planes too and destroys the colour (magenta
    # flood, green crush — found 2026-11-17 on the glass-film proof,
    # where grade+bloom combined for the first time). Pin the graph
    # to planar RGB (gbrp) across split/lut/blur/blend, then back to
    # yuv420p for the grain + encode.
    graph = "[0:v]%s,format=gbrp[g];" % ",".join(list(base_vf) + grade)
    graph += "[g]split[a][b];[b]%s,gblur=sigma=%.1f[hb];" % (lut, sigma)
    graph += ("[a][hb]blend=all_mode=screen:all_opacity=%.3f"
              ",format=yuv420p" % bloom["strength"])
    if grain:
        graph += ",noise=alls=%d:allf=t" % grain
    graph += "[vout]"
    return ["-filter_complex", graph, "-map", "[vout]"]


def _ffprobe(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-count_frames",
         "-select_streams", "v:0",
         "-show_entries",
         "stream=codec_name,width,height,avg_frame_rate,nb_frames,"
         "nb_read_frames",
         "-show_entries", "format=duration,size",
         "-of", "json", path],
        capture_output=True, text=True, timeout=300)
    return json.loads(out.stdout or "{}")


# ---------------------------------------------------------------------------
# Audio mux (audio wave): the project's audio track is muxed into the
# finished MP4 in a separate ffmpeg pass AFTER the video encode —
# the video stream is copied bit-exact, so a render with no audio
# (or the option off) is byte-identical to the silent lane. The
# video duration governs: the audio is delayed by `offset` (or
# trimmed into with input seeking when negative), padded with
# silence if short, and cut at the render duration — never
# -shortest.
# ---------------------------------------------------------------------------

def _sanitize_audio_spec(spec):
    """Mirror of the page's sanitizeAudio, reduced to what the mux
    needs: {src, offset} or None."""
    if not isinstance(spec, dict):
        return None
    src = spec.get("src")
    if not isinstance(src, str) or not src.strip():
        return None
    return {"src": src,
            "offset": _clampf(spec.get("offset"), -30, 30, 0.0)}


def _resolve_audio_src(src, audio_base=None):
    cands = []
    if os.path.isabs(src):
        cands.append(src)
    if audio_base:
        cands.append(os.path.join(audio_base, src))
    cands.append(os.path.join(PAGE_DIR, src))
    cands.append(os.path.join(os.getcwd(), src))
    for c in cands:
        if c and os.path.isfile(c):
            return os.path.abspath(c)
    return None


def _mux_audio(video_path, audio_path, offset, duration):
    """Mux audio_path into video_path (video stream copied). Returns
    the audio stream's probe facts."""
    tmp = video_path + ".mux.mp4"
    cmd = ["ffmpeg", "-y", "-i", video_path]
    if offset < 0:
        cmd += ["-ss", "%.3f" % (-offset)]
    cmd += ["-i", audio_path]
    af = []
    if offset > 0:
        af.append("adelay=%d:all=1" % int(round(offset * 1000)))
    af.append("apad")
    cmd += ["-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
            "-af", ",".join(af), "-t", "%.3f" % duration,
            "-movflags", "+faststart", tmp]
    proc = subprocess.run(cmd, capture_output=True, text=True,
                          timeout=600)
    if proc.returncode != 0:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise RuntimeError("audio mux failed: " + (
            proc.stderr.strip().splitlines()[-1]
            if proc.stderr.strip() else "?"))
    os.replace(tmp, video_path)
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "a:0",
         "-show_entries", "stream=codec_name",
         "-show_entries", "format=duration",
         "-of", "json", video_path],
        capture_output=True, text=True, timeout=120)
    probe = json.loads(out.stdout or "{}")
    stream = (probe.get("streams") or [{}])[0]
    return {"codec": stream.get("codec_name"),
            "durationSec": (probe.get("format") or {}).get("duration")}


class _DeterministicRender:
    """One frame-stepped render of a polished state. See module notes."""

    def __init__(self, driver):
        self.d = driver

    # -- stage sizing ------------------------------------------------------
    def _fit_stage(self, page, target_w=None, target_h=None):
        target_w = RENDER_W if target_w is None else target_w
        target_h = RENDER_H if target_h is None else target_h
        js = ("() => { const m = document.getElementById('stage')"
              ".getBoundingClientRect();"
              " const f = document.getElementById('frame')"
              ".getBoundingClientRect();"
              " return {cw: m.width, ch: m.height, x: f.x, y: f.y,"
              " width: f.width, height: f.height}; }")

        def measure():
            # fitFrame is driven by ResizeObserver / window resize; an
            # idle headless page may not produce a rendering frame for
            # the observer, so refit explicitly (the page listens for
            # window 'resize' -> fitFrame) before trusting a measure.
            page.evaluate(
                "() => window.dispatchEvent(new Event('resize'))")
            return page.evaluate(js)

        # The page's fitFrame fits the frame INSIDE the stage area with
        # a 6px inset, at the project's aspect (16:9 landscape, 9:16
        # portrait). So the stage area must be target_w + 6 wide and at
        # least target_h + 6 high for the frame itself to be exactly
        # target_w x target_h.
        target_cw = target_w + 6
        target_ch = target_h + 6
        m = measure()
        for _ in range(10):
            if (abs(m["width"] - target_w) <= 1.5
                    and abs(m["height"] - target_h) <= 1.5):
                break
            vp = page.viewport_size
            nw = int(vp["width"] + round(target_cw - m["cw"]))
            nh = vp["height"]
            if m["ch"] < target_ch:
                nh = int(vp["height"] + round(target_ch - m["ch"]))
            if nw == vp["width"] and nh == vp["height"]:
                break
            page.set_viewport_size({"width": max(900, nw),
                                    "height": max(650, nh)})
            page.wait_for_timeout(130)
            m = measure()
        return m

    # -- main entry ----------------------------------------------------------
    def run(self, state, output, fps=120, keep_frames_dir=None, scale=1.0,
            blur=0, audio=True, audio_base=None):
        if int(fps) not in RENDER_FPS:
            raise ValueError(
                "fps must be one of %s (got %r) — renders are 90 or 120 "
                "fps by doctrine" % (RENDER_FPS, fps))
        fps = int(fps)
        scale = float(scale or 1)
        if not (0.5 <= scale <= 3.0):
            raise ValueError(
                "scale must be between 0.5 and 3 (got %r)" % (scale,))
        # motion blur: K sub-frames per output frame, blended with
        # ffmpeg tmix (the GSAP lane's proven recipe). 0/1 = off, and
        # the off path below is byte-identical to the pre-blur lane.
        blur = int(blur or 0)
        if blur < 0 or blur > 6:
            raise ValueError(
                "blur must be between 0 and 6 sub-frames (got %r)"
                % (blur,))
        K = max(1, blur)
        # stage orientation: portrait projects capture at 720x1280
        # (scale 1.5 -> exactly 1080x1920); landscape at RENDER_W/H.
        if str(state.get("stage") or "").lower() == "portrait":
            base_w, base_h = 720, 1280
        else:
            base_w, base_h = RENDER_W, RENDER_H
        out_w = int(round(base_w * scale))
        out_h = int(round(base_h * scale))
        t_wall = time.time()
        polished, summary = polish_state(state)
        post = _sanitize_post(polished.get("post"))
        audio_spec = (_sanitize_audio_spec(polished.get("audio"))
                      if audio else None)
        duration = float(polished.get("duration") or 10)
        n_frames = int(round(duration * fps))
        if n_frames < 2:
            raise RuntimeError("timeline too short to render")
        dt_ms = 1000.0 / fps

        output = os.path.abspath(output)
        os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
        if keep_frames_dir:
            frames_dir = os.path.abspath(keep_frames_dir)
            os.makedirs(frames_dir, exist_ok=True)
            keep = True
        else:
            frames_dir = tempfile.mkdtemp(prefix="motiq-frames-", dir=HERE)
            keep = False

        self.d._ensure_http()
        self.d._ensure_browser()
        url = "http://127.0.0.1:%d/index.html" % self.d.port
        context = self.d._browser.new_context(
            viewport={"width": 2000, "height": 1250},
            device_scale_factor=1)
        context.add_init_script(VCLOCK_JS)
        # the page disables its post-grade CSS preview under this flag,
        # so captured frames are graded once — by the encode, below
        context.add_init_script("window.__MOTIQ_RENDER__ = true;")
        page = context.new_page()
        probes = {}
        vclock_errors = []
        rect = None
        try:
            page.goto(url, wait_until="load", timeout=30000)
            # poll for the API (never wait_for_function: its default
            # polling rides the page's now-virtualised rAF)
            for _ in range(150):
                if page.evaluate("() => !!window.__motiq"):
                    break
                page.wait_for_timeout(100)
            else:
                raise RuntimeError("window.__motiq never appeared")
            if "MOTIQ" not in page.title():
                raise RuntimeError("render page title is not MOTIQ")

            # -- virtual clock sanity: time must be frozen until stepped --
            p1 = page.evaluate("() => performance.now()")
            page.wait_for_timeout(160)
            p2 = page.evaluate("() => performance.now()")
            if p1 != p2 or p1 > 16:
                raise RuntimeError(
                    "virtual clock failed: performance.now() moved on "
                    "its own (%r -> %r)" % (p1, p2))
            page.evaluate(
                "() => { window.__rafProbe = 0;"
                " requestAnimationFrame(() => { window.__rafProbe = 1; }); }")
            page.wait_for_timeout(120)
            if page.evaluate("() => window.__rafProbe") != 0:
                raise RuntimeError("virtual clock failed: rAF fired "
                                   "without a step")
            page.evaluate("() => window.__vclock.step(16)")
            if page.evaluate("() => window.__rafProbe") != 1:
                raise RuntimeError("virtual clock failed: rAF did not "
                                   "fire on step")

            page.evaluate(
                "() => (document.fonts && document.fonts.ready)"
                " ? document.fonts.ready.then(() => true) : true")
            rect = self._fit_stage(page, base_w, base_h)

            # -- load the polished motion file ------------------------------
            page.evaluate("s => window.__motiq.loadState(s)", polished)
            page.evaluate(
                "() => (document.fonts && document.fonts.ready)"
                " ? document.fonts.ready.then(() => true) : true")

            # settle page-setup tweens (theme/glow crossfades from
            # loadState) under virtual time — a FIXED step count, so the
            # sequence is identical on every run
            settle = int(round(1.2 * fps))
            page.evaluate(
                "([n, dt]) => { for (let i = 0; i < n; i++)"
                " window.__vclock.step(dt); }",
                [settle, dt_ms])
            page.evaluate("() => window.__motiq.stop()")
            page.evaluate(
                "() => { document.getAnimations().forEach(a => {"
                " try { a.pause(); a.currentTime = 0; } catch (e) {} }); }")
            rect = self._fit_stage(page, base_w, base_h)

            cdp = context.new_cdp_session(page)
            cdp.send("Page.enable", {})

            def capture(i, name=None):
                resp = cdp.send("Page.captureScreenshot", {
                    "format": "png",
                    "clip": {"x": rect["x"], "y": rect["y"],
                             "width": rect["width"],
                             "height": rect["height"], "scale": scale},
                    "captureBeyondViewport": False,
                })
                with open(os.path.join(
                        frames_dir,
                        name or ("frame_%05d.png" % i)), "wb") as fh:
                    fh.write(base64.b64decode(resp["data"]))

            wrap_js = ("() => { const f = document.getElementById('frame')"
                       ".getBoundingClientRect();"
                       " const w = document.getElementById('motionWrap')"
                       ".getBoundingClientRect();"
                       " return {cx: (w.x + w.width / 2) - f.x,"
                       " cy: (w.y + w.height / 2) - f.y}; }")

            fx = polished.get("fx") or []
            fx_mid = None
            if fx:
                fx_mid = int(round(((float(fx[0].get("a", 0))
                                     + float(fx[0].get("b", 0))) / 2.0)
                                   * fps))
                fx_mid = max(0, min(n_frames - 1, fx_mid))

            step_js = ("([dt, ms]) => { window.__vclock.step(dt);"
                       " const as = document.getAnimations();"
                       " for (const a of as) {"
                       "   try { a.pause(); a.currentTime = ms; }"
                       "   catch (e) {} } }")
            capture(0)
            base = page.evaluate(wrap_js)
            probes["frame0"] = {"frame": 0, "t": 0.0, **base}
            page.evaluate("() => window.__motiq.play()")
            mid = None
            if K == 1:
                for i in range(1, n_frames):
                    page.evaluate(step_js, [dt_ms, i * dt_ms])
                    capture(i)
                    if i == fx_mid:
                        mid = page.evaluate(wrap_js)
            else:
                # motion blur: step the virtual clock in K sub-steps
                # per output frame and capture every sub-frame; the
                # encoder averages each group of K with tmix, so a
                # fast element smears across its shutter window
                # instead of strobing. Sub-frame s shows timeline
                # time (s + 1) * dt / K (trailing shutter).
                sub_dt = dt_ms / K
                total_sub = n_frames * K
                for s in range(total_sub):
                    page.evaluate(step_js,
                                  [sub_dt, (s + 1) * sub_dt])
                    capture(s, "sub_%06d.png" % s)
                    if fx_mid is not None and (s + 1) == (fx_mid + 1) * K:
                        mid = page.evaluate(wrap_js)
            last = page.evaluate(wrap_js)
            probes["last"] = {"frame": n_frames - 1,
                              "t": (n_frames - 1) / fps, **last}
            if mid is not None:
                disp = ((mid["cx"] - base["cx"]) ** 2
                        + (mid["cy"] - base["cy"]) ** 2) ** 0.5
                probes["fxMid"] = {
                    "frame": fx_mid, "t": fx_mid / fps, **mid,
                    "displacementPx": round(disp, 1),
                    "clip": {"a": fx[0].get("a"), "b": fx[0].get("b"),
                             "name": fx[0].get("name")},
                }
            vclock_errors = page.evaluate(
                "() => window.__vclock.errors()")
            try:
                page.evaluate("() => window.__motiq.stop()")
            except Exception:
                pass
        finally:
            try:
                context.close()
            except Exception:
                pass

        # -- encode ------------------------------------------------------------
        # The post chain (grade / bloom / grain) rides the encode: with
        # no post, the command is byte-identical to the pre-polish lane.
        if K == 1:
            in_args = ["-framerate", str(fps),
                       "-i", os.path.join(frames_dir, "frame_%05d.png")]
            base_vf = ["scale=%d:%d:flags=lanczos" % (out_w, out_h)]
        else:
            # sub-frames arrive at fps*K; tmix averages each trailing
            # window of K, select keeps the last sub-frame of each
            # group, setpts retimes the survivors onto the fps grid
            in_args = ["-framerate", str(fps * K),
                       "-i", os.path.join(frames_dir, "sub_%06d.png")]
            base_vf = ["tmix=frames=%d,select='not(mod(n+1\\,%d))',"
                       "setpts=N/(%d*TB),scale=%d:%d:flags=lanczos"
                       % (K, K, fps, out_w, out_h)]
        cmd = (["ffmpeg", "-y"] + in_args
               + _post_encode_args(post, base_vf)
               + ["-c:v", "libx264", "-crf", "17",
                  "-pix_fmt", "yuv420p", "-r", str(fps),
                  "-movflags", "+faststart",
                  output])
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=1200)
        if proc.returncode != 0:
            raise RuntimeError("ffmpeg failed: " + (
                proc.stderr.strip().splitlines()[-1]
                if proc.stderr.strip() else "?"))
        probe = _ffprobe(output)
        stream = (probe.get("streams") or [{}])[0]
        read_frames = stream.get("nb_read_frames")
        try:
            read_frames = int(read_frames)
        except (TypeError, ValueError):
            read_frames = None
        result = {
            "output": output,
            "method": "deterministic-frame-step",
            "source": "motion-file (project state JSON), polished",
            "fps": fps,
            "scale": scale,
            "blur": K if K > 1 else 0,
            "subFrames": n_frames * K if K > 1 else None,
            "stage": str(state.get("stage") or "landscape").lower(),
            "post": post,
            "frames": n_frames,
            "duration": duration,
            "width": stream.get("width"),
            "height": stream.get("height"),
            "bytes": os.path.getsize(output),
            "polish": summary,
            "probes": probes,
            "stageRect": rect,
            "vclockErrors": vclock_errors,
            "verified": {
                "codec": stream.get("codec_name"),
                "avgFrameRate": stream.get("avg_frame_rate"),
                "framesRead": read_frames,
                "framesExpected": n_frames,
                "framesWithinTolerance": (
                    read_frames is not None
                    and abs(read_frames - n_frames) <= 2),
                "durationSec": (probe.get("format") or {}).get("duration"),
            },
            "renderSeconds": round(time.time() - t_wall, 1),
        }
        # -- audio mux (audio wave): a separate pass over the finished
        # encode; the video stream is copied, so the silent path above
        # stays byte-identical when there is no audio / it is off.
        if audio_spec:
            src_path = _resolve_audio_src(audio_spec["src"], audio_base)
            if src_path:
                facts = _mux_audio(output, src_path,
                                   audio_spec["offset"], duration)
                result["audio"] = {"muxed": True, "src": src_path,
                                   "offset": audio_spec["offset"], **facts}
                result["bytes"] = os.path.getsize(output)
            else:
                result["audio"] = {
                    "muxed": False,
                    "reason": "audio file not found: %s"
                              % audio_spec["src"]}
        else:
            result["audio"] = None
        if keep:
            result["framesDir"] = frames_dir
        else:
            for name in os.listdir(frames_dir):
                try:
                    os.remove(os.path.join(frames_dir, name))
                except OSError:
                    pass
            try:
                os.rmdir(frames_dir)
            except OSError:
                pass
        return result


# -- motion-file tools on the driver ----------------------------------------

def _driver_export_project(self, path):
    """Write the current page state (the motion file) to disk as JSON."""
    self._require_open()
    path = os.path.abspath(path)
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    state = self.get_state()
    with open(path, "w") as fh:
        json.dump(state, fh, indent=2)
    return {
        "path": path,
        "bytes": os.path.getsize(path),
        "word": state.get("word"),
        "duration": state.get("duration"),
        "clips": {
            "bg": len(state.get("bg", [])),
            "motion": len(state.get("motion", [])),
            "fx": len(state.get("fx", [])),
            "words": len(state.get("words", [])),
            "elements": len(state.get("elements", [])),
        },
    }


def _driver_render_file(self, path, output, fps=120, keep_frames_dir=None,
                        scale=1.0, blur=0, audio=True):
    """Render a motion file from disk — no control page needed."""
    path = os.path.abspath(path)
    with open(path) as fh:
        state = json.load(fh)
    if not isinstance(state, dict) or "duration" not in state:
        raise ValueError("%s does not look like a MOTIQ motion file"
                         % path)
    result = _DeterministicRender(self).run(
        state, output, fps=fps, keep_frames_dir=keep_frames_dir,
        scale=scale, blur=blur, audio=audio,
        audio_base=os.path.dirname(path))
    result["motionFile"] = path
    return result


def _driver_render_current(self, output, fps=120, keep_frames_dir=None,
                           scale=1.0, blur=0, audio=True):
    """Render the control page's current state (exported internally)."""
    self._require_open()
    return _DeterministicRender(self).run(
        self.get_state(), output, fps=fps,
        keep_frames_dir=keep_frames_dir, scale=scale, blur=blur,
        audio=audio, audio_base=PAGE_DIR)


def _driver_analyze_audio(self, path, rate=50, output=None):
    """Waveform envelope + beat markers for an audio file
    (audio_analysis.py). Optionally writes the analysis JSON."""
    path = os.path.abspath(path)
    result = audio_analysis.analyze(path, rate=rate)
    result["audioFile"] = path
    if output:
        output = os.path.abspath(output)
        os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
        with open(output, "w") as fh:
            json.dump(result, fh, indent=2)
        result["analysisFile"] = output
    return result


def _driver_set_audio(self, spec):
    """Set (or clear, with None) the current project's audio track
    via the page API; returns the sanitized spec the page stored."""
    self._require_open()
    return {"audio": self.api("setAudio", spec)}


# -- speed wave: component + template libraries -----------------------------
# The page owns extraction / instantiation / slicing (window.__motiq:
# saveComponent, instantiateComponent, extractTemplate, applyTemplate);
# the server owns the on-disk libraries — components/<slug>.json and
# templates/<slug>.json beside index.html, in the fonts/ + audio/
# asset pattern. Names are slugified with the page's own rule, so a
# library file can never escape its folder.

def _lib_slug(name):
    slug = re.sub(r"[^a-z0-9]+", "-", str(name or "").lower()).strip("-")
    if not slug:
        raise ValueError("name %r has no usable characters" % (name,))
    return slug


def _lib_read(folder, name):
    path = os.path.join(folder, _lib_slug(name) + ".json")
    if not os.path.isfile(path):
        raise ValueError("no library entry named %r (%s)" % (name, path))
    with open(path) as fh:
        return path, json.load(fh)


def _lib_list(folder, kind):
    out = []
    if os.path.isdir(folder):
        for fname in sorted(os.listdir(folder)):
            if not fname.endswith(".json"):
                continue
            try:
                with open(os.path.join(folder, fname)) as fh:
                    data = json.load(fh)
            except (OSError, ValueError):
                continue
            entry = {"name": data.get("name", fname[:-5]),
                     "file": os.path.join(folder, fname)}
            if kind == "component":
                entry["elements"] = len(data.get("elements", []))
                entry["t0"] = data.get("t0")
            else:
                entry["title"] = data.get("title")
                entry["duration"] = (data.get("state") or {}).get("duration")
                entry["elements"] = len(
                    (data.get("state") or {}).get("elements", []))
            out.append(entry)
    return out


def _driver_save_component(self, name, ids=None):
    """Extract a named group of elements from the current project
    (page: saveComponent) and write it to components/<slug>.json."""
    self._require_open()
    comp = self.api("saveComponent", str(name), list(ids) if ids else None)
    if not comp:
        raise ValueError("nothing to save — no elements matched")
    slug = _lib_slug(name)
    comp["name"] = slug
    os.makedirs(COMPONENTS_DIR, exist_ok=True)
    path = os.path.join(COMPONENTS_DIR, slug + ".json")
    with open(path, "w") as fh:
        json.dump(comp, fh, indent=2)
    return {"path": path, "bytes": os.path.getsize(path), "name": slug,
            "elements": len(comp.get("elements", [])),
            "fx": len(comp.get("fx", [])),
            "rings": len(comp.get("rings", [])),
            "t0": comp.get("t0")}


def _driver_instantiate_component(self, name, at=None, dx=0.0, dy=0.0):
    """Instantiate a library component into the current project
    (page: instantiateComponent — fresh ids, references remapped)."""
    self._require_open()
    _path, comp = _lib_read(COMPONENTS_DIR, name)
    opts = {"dx": float(dx or 0), "dy": float(dy or 0)}
    if at is not None:
        opts["at"] = float(at)
    res = self.api("instantiateComponent", comp, opts)
    if not res:
        raise ValueError("component %r did not instantiate" % (name,))
    res = dict(res)
    res["component"] = comp.get("name", name)
    return res


def _driver_list_components(self):
    return {"components": _lib_list(COMPONENTS_DIR, "component")}


def _driver_save_template(self, name, range=None, title=None):
    """Save the current project (or a time-range slice of it — page:
    extractTemplate) as templates/<slug>.json."""
    self._require_open()
    state = self.api("extractTemplate", range)
    slug = _lib_slug(name)
    tpl = {"kind": "motiq-template", "version": 1, "name": slug,
           "title": title or slug, "state": state}
    os.makedirs(TEMPLATES_DIR, exist_ok=True)
    path = os.path.join(TEMPLATES_DIR, slug + ".json")
    with open(path, "w") as fh:
        json.dump(tpl, fh, indent=2)
    return {"path": path, "bytes": os.path.getsize(path), "name": slug,
            "title": tpl["title"], "duration": state.get("duration"),
            "elements": len(state.get("elements", []))}


def _driver_new_from_template(self, name, title=None, duration=None):
    """Create a new project from a library template in one call
    (page: applyTemplate — loadState with overrides)."""
    self._require_open()
    _path, tpl = _lib_read(TEMPLATES_DIR, name)
    opts = {}
    if title is not None:
        opts["title"] = str(title)
    if duration is not None:
        opts["duration"] = float(duration)
    res = self.api("applyTemplate", tpl, opts) or {}
    status = self.status()
    status.update({"template": tpl.get("name", name),
                   "title": res.get("title")})
    return status


def _driver_list_templates(self):
    return {"templates": _lib_list(TEMPLATES_DIR, "template")}


def _driver_import_timing(self, path, output, style="captions",
                          accent="#ff7d1f", theme="midnight", tail=1.2,
                          gap=0.7):
    """Convert a word/line timing JSON into a MOTIQ motion file."""
    path = os.path.abspath(path)
    output = os.path.abspath(output)
    with open(path) as fh:
        timing = json.load(fh)
    project, report = timing_import.build_project(
        timing, style=style, accent=accent, theme=theme, tail=tail,
        gap=gap)
    os.makedirs(os.path.dirname(output) or ".", exist_ok=True)
    with open(output, "w") as fh:
        json.dump(project, fh, indent=2)
    report.update({"timingFile": path, "projectFile": output,
                   "bytes": os.path.getsize(output)})
    return report


MotiqDriver.export_project = _driver_export_project
MotiqDriver.render_file = _driver_render_file
MotiqDriver.render_current = _driver_render_current
MotiqDriver.import_timing = _driver_import_timing
MotiqDriver.analyze_audio = _driver_analyze_audio
MotiqDriver.set_audio = _driver_set_audio
MotiqDriver.save_component = _driver_save_component
MotiqDriver.instantiate_component = _driver_instantiate_component
MotiqDriver.list_components = _driver_list_components
MotiqDriver.save_template = _driver_save_template
MotiqDriver.new_from_template = _driver_new_from_template
MotiqDriver.list_templates = _driver_list_templates


class _QuietHandler(SimpleHTTPRequestHandler):
    def log_message(self, *args):  # keep stderr for real diagnostics only
        pass


DRIVER = MotiqDriver()


# --------------------------------------------------------------------------
# Tools. Every tool maps onto the window.__motiq API documented in ../API.md.
# --------------------------------------------------------------------------

def _obj(props, required=None):
    return {
        "type": "object",
        "properties": props,
        "required": required or [],
        "additionalProperties": False,
    }


_RANGE = {
    "type": "object",
    "properties": {
        "a": {"type": "number", "description": "Range start, seconds."},
        "b": {"type": "number", "description": "Range end, seconds."},
    },
    "required": ["a", "b"],
    "additionalProperties": False,
}

TOOLS = [
    {
        "name": "motiq_status",
        "description": "Is the MOTIQ page open? If so, a summary of the "
                       "current project (word, theme, type, duration, "
                       "selection, clip counts, playing, playhead time).",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_open",
        "description": "Open the MOTIQ page in the persistent browser "
                       "(local playground by default). No-op if already "
                       "open unless reload=true.",
        "inputSchema": _obj({
            "url": {"type": "string",
                    "description": "Override URL (e.g. the live site)."},
            "reload": {"type": "boolean", "default": False},
        }),
    },
    {
        "name": "motiq_set_word",
        "description": "Replace the stage word (max 14 characters).",
        "inputSchema": _obj(
            {"text": {"type": "string"}}, required=["text"]),
    },
    {
        "name": "motiq_run",
        "description": "Run a natural-language prompt command exactly like "
                       "typing it into MOTIQ's prompt bar. Commands chain: "
                       "'bounce then change the word to ASHFAN', 'change the "
                       "word motion to Ashfan after the bounce'. Prompts "
                       "also control elements: 'bounce the circle', "
                       "'move it up', 'add text SALE'.",
        "inputSchema": _obj(
            {"command": {"type": "string"}}, required=["command"]),
    },
    {
        "name": "motiq_add_word_clip",
        "description": "Add a WORD clip: at the given time the stage word "
                       "becomes text and stays until the next word clip "
                       "(e.g. word MOTION bounces, then becomes ASHFAN). "
                       "Give time (seconds) or a range (its start is used); "
                       "default is the current playhead/selection. With "
                       "progressive=true the letters CONVERT one by one "
                       "from the previous word, completing at end_seconds "
                       "(pair it with an effect clip over the same range "
                       "to convert WHILE the effect runs, finishing "
                       "before the effect ends).",
        "inputSchema": _obj(
            {
                "text": {"type": "string"},
                "time": {"type": "number"},
                "range": _RANGE,
                "progressive": {"type": "boolean"},
                "end_seconds": {"type": "number"},
            },
            required=["text"]),
    },
    {
        "name": "motiq_inbox",
        "description": "Read the page's Jarvis inbox: prompts the user "
                       "typed into MOTIQ that it could not do yet. This "
                       "is the self-extension queue — items here are "
                       "requests to grow MOTIQ's code.",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_apply_element_effect",
        "description": "Fire an effect on an ELEMENT now (same effect "
                       "names as the word: bounce, drop, spin, glitch, "
                       "melt, big, small, ...). The element animates on "
                       "its own wrapper; big/small resize it persistently.",
        "inputSchema": _obj(
            {
                "id": {"type": "string"},
                "name": {"type": "string"},
            },
            required=["id", "name"]),
    },
    {
        "name": "motiq_add_element_effect_clip",
        "description": "Add an FX clip whose effect fires on an ELEMENT "
                       "during playback (the fx entry carries "
                       "target=<element id>).",
        "inputSchema": _obj(
            {
                "id": {"type": "string"},
                "name": {"type": "string"},
                "range": _RANGE,
            },
            required=["id", "name", "range"]),
    },
    {
        "name": "motiq_apply_effect",
        "description": "Fire an effect now, or — with range — add it as an "
                       "FX clip on that range instead. Clippable: bounce, "
                       "melt, explode, spin, wave, shake, drop, rise, flip, "
                       "swing, zoom, stretch, blur, glitch, typewriter, "
                       "scramble, fly. State effects: italics, upright, big, "
                       "small, slow, fast, neon, plain, rainbow, color, "
                       "reset.",
        "inputSchema": _obj(
            {
                "name": {"type": "string"},
                "range": _RANGE,
            },
            required=["name"],
        ),
    },
    {
        "name": "motiq_set_theme",
        "description": "Set the PIECE's colour theme (the look of the "
                       "motion being made — stage + export/render only; "
                       "MOTIQ's own UI never changes): midnight | bone | "
                       "forest | cobalt.",
        "inputSchema": _obj(
            {"name": {"type": "string",
                      "enum": ["midnight", "bone", "forest", "cobalt"]}},
            required=["name"]),
    },
    {
        "name": "motiq_set_type",
        "description": "Set the PIECE's type style for the word "
                       "(stage-scoped, like the theme): grotesk | serif | "
                       "mono.",
        "inputSchema": _obj(
            {"name": {"type": "string",
                      "enum": ["grotesk", "serif", "mono"]}},
            required=["name"]),
    },
    {
        "name": "motiq_set_duration",
        "description": "Set the timeline length in seconds (the page "
                       "clamps to 5–30). Returns the resulting status.",
        "inputSchema": _obj(
            {"seconds": {"type": "number"}}, required=["seconds"]),
    },
    {
        "name": "motiq_select_range",
        "description": "Select a timeline range in seconds "
                       "(order-insensitive). Omit a/b to clear the "
                       "selection.",
        "inputSchema": _obj({
            "a": {"type": "number"},
            "b": {"type": "number"},
        }),
    },
    {
        "name": "motiq_set_background",
        "description": "Set the stage background for a range (default: "
                       "selection, else whole timeline). Overlapping "
                       "segments are replaced. spec.kind: theme | color "
                       "(spec.value = CSS colour) | glass | image "
                       "(spec.value = data URL).",
        "inputSchema": _obj(
            {
                "spec": {
                    "type": "object",
                    "properties": {
                        "kind": {"type": "string",
                                 "enum": ["theme", "color", "glass",
                                          "image"]},
                        "value": {"type": "string"},
                    },
                    "required": ["kind"],
                    "additionalProperties": False,
                },
                "range": _RANGE,
            },
            required=["spec"],
        ),
    },
    {
        "name": "motiq_add_element",
        "description": "Add an element to the stage; returns its id. "
                       "spec: {kind: image|text|shape, src (image URL or "
                       "data URL), text, shape: circle|rect|pill|soft, "
                       "color, x, y (centre, 0–1), scale, depth: "
                       "back|mid|front, a, b (visible range in seconds), "
                       "plus polish fields: fadeIn/fadeOut (seconds), "
                       "grad [c1, c2], glow (colour), weight, italic, "
                       "w (rect/pill width multiplier), count {from, to, "
                       "prefix, suffix, decimals, commas} — an eased "
                       "count-up across the element's visible range}.",
        "inputSchema": _obj(
            {"spec": {"type": "object"}},
            required=["spec"]),
    },
    {
        "name": "motiq_update_element",
        "description": "Patch an element: any of x, y, scale, depth, a, b, "
                       "text, color, src, shape, opacity, fadeIn, fadeOut, "
                       "grad, glow, weight, italic, w, count (null clears "
                       "grad/glow/weight/count).",
        "inputSchema": _obj(
            {
                "id": {"type": "string"},
                "patch": {"type": "object"},
            },
            required=["id", "patch"]),
    },
    {
        "name": "motiq_remove_element",
        "description": "Remove an element by id.",
        "inputSchema": _obj(
            {"id": {"type": "string"}}, required=["id"]),
    },
    {
        "name": "motiq_record_path",
        "description": "Store a motion path as the motion clip for a "
                       "range (replaces any clip on the exact same range). "
                       "points: [{t, x, y}] — t in seconds from clip start, "
                       "x/y normalised 0–1 relative to the stage.",
        "inputSchema": _obj(
            {
                "points": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {
                            "t": {"type": "number"},
                            "x": {"type": "number"},
                            "y": {"type": "number"},
                        },
                        "required": ["t", "x", "y"],
                        "additionalProperties": False,
                    },
                },
                "range": _RANGE,
            },
            required=["points", "range"]),
    },
    {
        "name": "motiq_add_effect_clip",
        "description": "Add an FX clip {a, b, name} without firing it. "
                       "During playback the effect fires when the playhead "
                       "enters the clip, over any motion clip underneath.",
        "inputSchema": _obj(
            {"name": {"type": "string"}, "range": _RANGE},
            required=["name", "range"]),
    },
    {
        "name": "motiq_remove_clip",
        "description": "Remove a clip by track + index (indexes follow "
                       "getState() order). Tracks: bg | motion (mo) | fx | "
                       "words (wd) | elements (el).",
        "inputSchema": _obj(
            {
                "track": {"type": "string"},
                "index": {"type": "integer", "minimum": 0},
            },
            required=["track", "index"]),
    },
    {
        "name": "motiq_play",
        "description": "Start playback from the current playhead.",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_pause",
        "description": "Pause playback.",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_stop",
        "description": "Stop playback and rewind to 0.",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_seek",
        "description": "Move the playhead to a time in seconds; background, "
                       "motion offset and element visibility are applied "
                       "for that time.",
        "inputSchema": _obj(
            {"time": {"type": "number"}}, required=["time"]),
    },
    {
        "name": "motiq_get_state",
        "description": "Return the full project state as JSON (word, "
                       "theme, type, duration, selection, bg/motion/fx/"
                       "words/elements tracks, ui).",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_load_state",
        "description": "Replace the whole project with a state object as "
                       "returned by motiq_get_state.",
        "inputSchema": _obj(
            {"state": {"type": "object"}}, required=["state"]),
    },
    {
        "name": "motiq_screenshot",
        "description": "Save a PNG of the stage frame (or the full "
                       "viewport with full=true) and return its path.",
        "inputSchema": _obj(
            {
                "path": {"type": "string"},
                "full": {"type": "boolean", "default": False},
            },
            required=["path"]),
    },
    {
        "name": "motiq_export_project",
        "description": "Export the current project state — the MOTION "
                       "FILE — to a JSON file on disk. This file is what "
                       "motiq_render_file renders. Requires the page to "
                       "be open.",
        "inputSchema": _obj(
            {"path": {"type": "string"}}, required=["path"]),
    },
    {
        "name": "motiq_render",
        "description": "Render the CURRENT project (exported internally "
                       "as a motion file) to a finished MP4 — the real "
                       "render lane, NOT a screen recording. The state "
                       "is polished first (path smoothing, curvature "
                       "velocity shaping, overshoot + settle — see the "
                       "returned polish summary), then rendered "
                       "deterministically frame by frame under a virtual "
                       "clock at exactly 90 or 120 fps, stage at "
                       "1280x720, H.264 CRF 17. A project `post` chain "
                       "(grade / bloom / grain) is applied in the "
                       "encode and reported in the result. Same input "
                       "always gives the same frames. Slow on this VM "
                       "(software rendering): allow several minutes "
                       "for a 5 s piece at 120 fps.",
        "inputSchema": _obj(
            {
                "output": {"type": "string"},
                "fps": {"type": "integer", "enum": [90, 120],
                        "default": 120},
                "scale": {"type": "number", "default": 1,
                          "description": "Render scale: the stage is "
                                         "captured at this multiple of "
                                         "1280x720 (1.5 = true 1920x1080, "
                                         "2 = 2560x1440). Default 1."},
                "blur": {"type": "integer", "default": 0, "minimum": 0,
                         "maximum": 6,
                         "description": "Motion blur: sub-frames per "
                                        "output frame, blended with "
                                        "tmix (2-6; 0/1 = off). Costs "
                                        "that many times the captures."},
                "audio": {"type": "boolean", "default": True,
                          "description": "Mux the project's audio "
                                         "track (audio.src at "
                                         "audio.offset) into the MP4 "
                                         "as AAC after the encode. "
                                         "Only applies when the "
                                         "project carries audio; with "
                                         "no audio or false, the "
                                         "encode is byte-identical to "
                                         "the silent lane."},
                "keep_frames_dir": {
                    "type": "string",
                    "description": "If given, the captured PNG frames "
                                   "are kept in this directory."},
            },
            required=["output"]),
    },
    {
        "name": "motiq_render_file",
        "description": "Render a MOTION FILE (project state JSON, e.g. "
                       "from motiq_export_project) to a finished MP4. "
                       "Identical pipeline to motiq_render — polish "
                       "pass, then deterministic virtual-clock frame "
                       "stepping at 90 or 120 fps, 1280x720, H.264 "
                       "CRF 17 (a project `post` chain is applied in "
                       "the encode) — but the render never depends on "
                       "the control page or on real-time playback. Does "
                       "not require motiq_open.",
        "inputSchema": _obj(
            {
                "path": {"type": "string",
                         "description": "Motion file (.json) to render."},
                "output": {"type": "string"},
                "fps": {"type": "integer", "enum": [90, 120],
                        "default": 120},
                "scale": {"type": "number", "default": 1,
                          "description": "Render scale: the stage is "
                                         "captured at this multiple of "
                                         "1280x720 (1.5 = true 1920x1080, "
                                         "2 = 2560x1440). Default 1."},
                "blur": {"type": "integer", "default": 0, "minimum": 0,
                         "maximum": 6,
                         "description": "Motion blur: sub-frames per "
                                        "output frame, blended with "
                                        "tmix (2-6; 0/1 = off). Costs "
                                        "that many times the captures."},
                "audio": {"type": "boolean", "default": True,
                          "description": "Mux the project's audio "
                                         "track (audio.src at "
                                         "audio.offset) into the MP4 "
                                         "as AAC after the encode. The "
                                         "src resolves relative to "
                                         "the motion file, then the "
                                         "playground folder. Only "
                                         "applies when the project "
                                         "carries audio; with no "
                                         "audio or false, the encode "
                                         "is byte-identical to the "
                                         "silent lane."},
                "keep_frames_dir": {
                    "type": "string",
                    "description": "If given, the captured PNG frames "
                                   "are kept in this directory."},
            },
            required=["path", "output"]),
    },
    {
        "name": "motiq_analyze_audio",
        "description": "Analyze an audio file into a waveform "
                       "envelope + beat/onset markers (ffmpeg decode, "
                       "stdlib only): {duration, rate, peaks[], "
                       "beats[]}. The analysis is what a project's "
                       "audio spec stores — peaks draw the timeline "
                       "waveform and audio-reactive elements read "
                       "them; beats feed the beat source. Optionally "
                       "writes the analysis JSON to `output`.",
        "inputSchema": _obj(
            {
                "path": {"type": "string",
                         "description": "Audio file to analyze."},
                "rate": {"type": "integer", "default": 50, "minimum": 5,
                         "maximum": 100,
                         "description": "Envelope buckets per second."},
                "output": {"type": "string",
                           "description": "If given, the analysis "
                                          "JSON is written here."},
            },
            required=["path"]),
    },
    {
        "name": "motiq_set_audio",
        "description": "Set the current project's audio track via "
                       "the page API (see API.md): spec = {src, "
                       "name?, offset?, rate?, peaks?, beats?} — src "
                       "is a file path relative to the playground "
                       "folder (the fonts-style asset pattern, e.g. "
                       "\"audio/track.wav\") or an absolute path; "
                       "peaks/beats come from motiq_analyze_audio. "
                       "Pass spec as null to clear the track. "
                       "Returns the sanitized spec the page stored.",
        "inputSchema": _obj(
            {"spec": {"type": ["object", "null"],
                      "additionalProperties": True}},
            required=["spec"]),
    },
    {
        "name": "motiq_import_timing",
        "description": "Convert a word/line TIMING MAP (whisper-style "
                       "JSON: segments[] with start/end/text and "
                       "optional per-word timings, or a flat words[] "
                       "list) into a MOTIQ motion file whose timeline "
                       "is generated from the timings: one caption "
                       "element per line visible exactly [start, end], "
                       "one lyrichl word-highlight FX clip per line, "
                       "and a background cut on every line boundary. "
                       "Change one line in the timing file, re-import, "
                       "and the whole sequence re-renders. The result "
                       "is a project file — render it with "
                       "motiq_render_file.",
        "inputSchema": _obj(
            {
                "path": {"type": "string",
                         "description": "Timing JSON file to read."},
                "output": {"type": "string",
                           "description": "Project (.motiq.json) file "
                                          "to write."},
                "style": {"type": "string",
                          "enum": ["captions", "display"],
                          "default": "captions",
                          "description": "captions = lower-third "
                                         "lines, landscape; display = "
                                         "big centre lines, portrait."},
                "accent": {"type": "string", "default": "#ff7d1f",
                           "description": "Highlight accent colour."},
                "theme": {"type": "string", "default": "midnight"},
                "tail": {"type": "number", "default": 1.2,
                         "description": "Seconds of tail after the "
                                        "last line."},
                "gap": {"type": "number", "default": 0.7,
                        "description": "For flat words[] input: pause "
                                       "(seconds) that starts a new "
                                       "line."},
            },
            required=["path", "output"]),
    },
    {
        "name": "motiq_render_preview",
        "description": "PREVIEW ONLY — quick real-time CDP screencast "
                       "of the playing page, cropped to the stage. Low, "
                       "variable frame rate on this VM; NOT polished, "
                       "NOT frame-exact, NOT a deliverable. Use "
                       "motiq_render / motiq_render_file for real "
                       "renders. Never present this file as a finished "
                       "render.",
        "inputSchema": _obj(
            {"output": {"type": "string"}}, required=["output"]),
    },
    {
        "name": "motiq_save_component",
        "description": "Save a named GROUP of elements from the "
                       "current project into the reusable component "
                       "library (components/<name>.json beside "
                       "index.html): the elements' full state (clips, "
                       "keys, masks, motion/audio fields), the FX "
                       "clips targeted at them, any rings they ride "
                       "and the font entries they use. ids omitted = "
                       "the elements overlapping the selected range, "
                       "or all elements when nothing is selected.",
        "inputSchema": _obj(
            {
                "name": {"type": "string",
                         "description": "Library name (slugified)."},
                "ids": {"type": "array", "items": {"type": "string"},
                        "description": "Element ids to include; "
                                       "omit for selection/all."},
            },
            required=["name"]),
    },
    {
        "name": "motiq_instantiate_component",
        "description": "Instantiate a library component into the "
                       "current project in one call: every element "
                       "gets a fresh id and all internal references "
                       "(follow leaders, FX targets, cursor-pulse "
                       "targets, ring membership) are remapped to "
                       "the new instances — nothing points at the "
                       "source project. at = timeline time the "
                       "component's first element lands on (default: "
                       "its saved timing); dx/dy shift positions in "
                       "stage fractions. Returns the id map.",
        "inputSchema": _obj(
            {
                "name": {"type": "string"},
                "at": {"type": "number",
                       "description": "Start time, seconds."},
                "dx": {"type": "number", "default": 0},
                "dy": {"type": "number", "default": 0},
            },
            required=["name"]),
    },
    {
        "name": "motiq_list_components",
        "description": "List the component library (name, element "
                       "count, saved start time t0, file).",
        "inputSchema": _obj({}),
    },
    {
        "name": "motiq_save_template",
        "description": "Save the current project as a scene "
                       "template (templates/<name>.json): the whole "
                       "project state, or — with range {a, b} — "
                       "that time slice re-based to 0 (tracks "
                       "clamped/shifted, duration = b - a; a ranged "
                       "template drops the audio track). title is "
                       "the template's display title.",
        "inputSchema": _obj(
            {
                "name": {"type": "string",
                         "description": "Library name (slugified)."},
                "range": _RANGE,
                "title": {"type": "string"},
            },
            required=["name"]),
    },
    {
        "name": "motiq_new_from_template",
        "description": "Create a new project from a library "
                       "template in one call: the template's state "
                       "replaces the current project (loadState), "
                       "with optional title / duration overrides. "
                       "Returns the project status plus the "
                       "template name and effective title.",
        "inputSchema": _obj(
            {
                "name": {"type": "string"},
                "title": {"type": "string"},
                "duration": {"type": "number"},
            },
            required=["name"]),
    },
    {
        "name": "motiq_list_templates",
        "description": "List the template library (name, title, "
                       "duration, element count, file).",
        "inputSchema": _obj({}),
    },
]


def _range_arg(args, key="range"):
    r = args.get(key)
    if r is None:
        return None
    return {"a": float(r["a"]), "b": float(r["b"])}


def call_tool(name, args):
    """Execute one tool; returns a JSON-able result object."""
    args = args or {}
    d = DRIVER
    if name == "motiq_status":
        return d.status()
    if name == "motiq_open":
        return d.open(url=args.get("url"),
                      reload=bool(args.get("reload", False)))
    if name == "motiq_set_word":
        d.api("setWord", str(args["text"]))
        return {"word": d.get_state().get("word")}
    if name == "motiq_run":
        d.api("run", str(args["command"]))
        return {"ran": args["command"]}
    if name == "motiq_add_word_clip":
        r = _range_arg(args)
        when = r if r is not None else args.get("time")
        opts = None
        if args.get("progressive"):
            opts = {"progressive": True}
            if args.get("end_seconds") is not None:
                opts["end"] = float(args["end_seconds"])
        clip = d.api("addWordClip", str(args["text"]), when, opts)
        return {"clip": clip, "words": d.get_state().get("words")}
    if name == "motiq_inbox":
        return {"items": d.api("inboxList")}
    if name == "motiq_apply_element_effect":
        d.api("runElementEffect", args["name"], args["id"])
        return {"fired": args["name"], "on": args["id"]}
    if name == "motiq_add_element_effect_clip":
        r = _range_arg(args)
        d.api("addEffectClip", args["name"], r, args["id"])
        return {"fx": d.get_state().get("fx")}
    if name == "motiq_apply_effect":
        r = _range_arg(args)
        if r is not None:
            d.api("applyEffect", args["name"], {"range": r})
            return {"clipped": args["name"], "range": r}
        d.api("applyEffect", args["name"])
        return {"fired": args["name"]}
    if name == "motiq_set_theme":
        d.api("setTheme", args["name"])
        return {"theme": args["name"]}
    if name == "motiq_set_type":
        d.api("setType", args["name"])
        return {"type": args["name"]}
    if name == "motiq_set_duration":
        d.api("setDuration", float(args["seconds"]))
        return d.status()
    if name == "motiq_select_range":
        if args.get("a") is None or args.get("b") is None:
            d.api("clearRange")
            return {"selection": None}
        d.api("selectRange", float(args["a"]), float(args["b"]))
        return {"selection": d.get_state().get("selection")}
    if name == "motiq_set_background":
        r = _range_arg(args)
        if r is not None:
            d.api("setBackground", args["spec"], r)
        else:
            d.api("setBackground", args["spec"])
        return {"bg": d.get_state().get("bg")}
    if name == "motiq_add_element":
        el_id = d.api("addElement", args["spec"])
        return {"id": el_id, "elements": d.get_state().get("elements")}
    if name == "motiq_update_element":
        d.api("updateElement", args["id"], args["patch"])
        return {"elements": d.get_state().get("elements")}
    if name == "motiq_remove_element":
        d.api("removeElement", args["id"])
        return {"elements": d.get_state().get("elements")}
    if name == "motiq_record_path":
        r = _range_arg(args)
        d.api("recordPath", args["points"], r)
        return {"motion": d.get_state().get("motion")}
    if name == "motiq_add_effect_clip":
        r = _range_arg(args)
        d.api("addEffectClip", args["name"], r)
        return {"fx": d.get_state().get("fx")}
    if name == "motiq_remove_clip":
        d.api("removeClip", args["track"], int(args["index"]))
        return d.status()
    if name == "motiq_play":
        d.api("play")
        return {"playing": True, "time": d.api("getTime")}
    if name == "motiq_pause":
        d.api("pause")
        return {"playing": False, "time": d.api("getTime")}
    if name == "motiq_stop":
        d.api("stop")
        return {"playing": False, "time": d.api("getTime")}
    if name == "motiq_seek":
        d.api("seek", float(args["time"]))
        return {"time": d.api("getTime")}
    if name == "motiq_get_state":
        return d.get_state()
    if name == "motiq_load_state":
        d.api("loadState", args["state"])
        return d.status()
    if name == "motiq_screenshot":
        return d.screenshot(args["path"], full=bool(args.get("full", False)))
    if name == "motiq_export_project":
        return d.export_project(args["path"])
    if name == "motiq_render":
        return d.render_current(
            args["output"],
            fps=int(args.get("fps", 120)),
            keep_frames_dir=args.get("keep_frames_dir"),
            scale=float(args.get("scale", 1) or 1),
            blur=int(args.get("blur", 0) or 0),
            audio=bool(args.get("audio", True)))
    if name == "motiq_render_file":
        return d.render_file(
            args["path"], args["output"],
            fps=int(args.get("fps", 120)),
            keep_frames_dir=args.get("keep_frames_dir"),
            scale=float(args.get("scale", 1) or 1),
            blur=int(args.get("blur", 0) or 0),
            audio=bool(args.get("audio", True)))
    if name == "motiq_analyze_audio":
        return d.analyze_audio(
            args["path"],
            rate=int(args.get("rate", 50) or 50),
            output=args.get("output"))
    if name == "motiq_set_audio":
        return d.set_audio(args.get("spec"))
    if name == "motiq_import_timing":
        return d.import_timing(
            args["path"], args["output"],
            style=str(args.get("style", "captions")),
            accent=str(args.get("accent", "#ff7d1f")),
            theme=str(args.get("theme", "midnight")),
            tail=float(args.get("tail", 1.2)),
            gap=float(args.get("gap", 0.7)))
    if name == "motiq_render_preview":
        return d.render_preview(args["output"])
    if name == "motiq_save_component":
        return d.save_component(
            args["name"],
            ids=[str(i) for i in args["ids"]] if args.get("ids") else None)
    if name == "motiq_instantiate_component":
        return d.instantiate_component(
            args["name"],
            at=float(args["at"]) if args.get("at") is not None else None,
            dx=float(args.get("dx", 0) or 0),
            dy=float(args.get("dy", 0) or 0))
    if name == "motiq_list_components":
        return d.list_components()
    if name == "motiq_save_template":
        return d.save_template(
            args["name"],
            range=_range_arg(args),
            title=str(args["title"]) if args.get("title") else None)
    if name == "motiq_new_from_template":
        return d.new_from_template(
            args["name"],
            title=str(args["title"]) if args.get("title") else None,
            duration=(float(args["duration"])
                      if args.get("duration") is not None else None))
    if name == "motiq_list_templates":
        return d.list_templates()
    raise ValueError("unknown tool: %s" % name)


# --------------------------------------------------------------------------
# JSON-RPC 2.0 / MCP plumbing (newline-delimited, stdio).
# --------------------------------------------------------------------------

def _send(obj):
    sys.stdout.write(json.dumps(obj) + "\n")
    sys.stdout.flush()


def _result(req_id, result):
    _send({"jsonrpc": "2.0", "id": req_id, "result": result})


def _error(req_id, code, message):
    _send({"jsonrpc": "2.0", "id": req_id,
           "error": {"code": code, "message": message}})


def handle(msg):
    method = msg.get("method", "")
    req_id = msg.get("id")
    params = msg.get("params") or {}

    if method == "initialize":
        _result(req_id, {
            "protocolVersion": params.get("protocolVersion",
                                          DEFAULT_PROTOCOL),
            "capabilities": {"tools": {}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
        return
    if method == "ping":
        if req_id is not None:
            _result(req_id, {})
        return
    if method.startswith("notifications/"):
        return  # notifications never get a response
    if method == "tools/list":
        _result(req_id, {"tools": TOOLS})
        return
    if method == "tools/call":
        name = params.get("name", "")
        try:
            value = call_tool(name, params.get("arguments"))
            text = json.dumps(value, indent=2, default=str)
            _result(req_id, {
                "content": [{"type": "text", "text": text}],
                "isError": False,
            })
        except Exception as exc:
            log("tool %s failed: %s" % (name, exc))
            _result(req_id, {
                "content": [{"type": "text",
                             "text": "%s: %s" % (type(exc).__name__, exc)}],
                "isError": True,
            })
        return
    if req_id is not None:
        _error(req_id, -32601, "method not found: %s" % method)


def main():
    log("MOTIQ MCP server starting (page dir: %s)" % PAGE_DIR)
    stdin = sys.stdin
    for line in stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            _error(None, -32700, "parse error: %s" % exc)
            continue
        try:
            handle(msg)
        except Exception as exc:  # a handler bug must not kill the server
            log("handler error:", exc)
            if msg.get("id") is not None:
                _error(msg["id"], -32603, "internal error: %s" % exc)
    DRIVER.close()
    log("stdin closed — MOTIQ MCP server exiting")


if __name__ == "__main__":
    main()
