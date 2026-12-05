#!/usr/bin/env python3
"""
MOTIQ polish pass — the "real feel of motion graphics", applied in pure
Python to a COPY of a MOTIQ project state (the motion file) before the
deterministic render. The user's recorded path is treated as DIRECTION
only; this pass adds the craft:

  1. Smoothing — each motion clip's points are resampled through a
     Catmull-Rom spline (hand jitter removed, C1-continuous route). If
     the spline would move the route too far from what the user drew
     (max deviation > 8% of stage width), it is blended back toward the
     raw polyline until it fits the budget — the route is never redrawn.
  2. Velocity shaping — travel along the smoothed path is re-timed by
     curvature: the word decelerates into direction changes and into
     the end of the path, and accelerates out of them, instead of
     moving at one constant linear speed. The clip's total duration is
     preserved exactly.
  3. Overshoot + settle — at the end of the (effective) travel, the word
     overshoots a few percent of the path length past the final point
     and eases back onto it. Skipped for closed loops. The settle is
     timed to complete before the page engine's own edge fade begins,
     so the engine then releases the word gently back to centre.

  4. Easing presets — a clip may carry an `ease` field ('linear',
     'easeOutExpo', 'easeOutBack', 'spring'; absent/'smooth' = the
     standard treatment above, byte-identical to before). A chosen
     easing REPLACES the velocity shaping on that clip instead of being
     flattened by it: travel is re-timed so the fraction of the path
     covered at time-fraction u is E(u). 'linear' = uniform arc-length
     speed, no overshoot. For 'easeOutBack'/'spring', E(u) rises above
     1 near the end, so travel extrapolates past the final point along
     the end tangent and settles back — the easing IS the overshoot,
     and step 3 is skipped for those clips. The smoothing deviation cap
     applies to every preset.

Everything is computed in stage pixels (1280x720) and converted back to
the state's normalised 0-1 coordinates. Pure stdlib, fully
deterministic: same motion file in -> same polished state out.

Element position KEYFRAMES (elements[].keys) are never touched by this
pass: keyframed positions are authoritative, finished motion — not
recorded direction — so they pass through byte-identical. Only motion
PATHS (the word track and elements[].motions) are polished.
"""

import bisect
import copy
import math

STAGE_W = 1280.0
STAGE_H = 720.0
MAX_DEV_PX = 0.08 * STAGE_W        # 102.4 px smoothing budget
SAMPLE_HZ = 240.0                  # dense sampling rate for polish maths
CORNER_SLOW = 2.2                  # slowness weight at the sharpest corner
END_SLOW = 0.9                     # extra slowness into the path end
START_SLOW = 0.7                   # extra slowness at the very start


# --------------------------------------------------------------------------
# small geometry helpers
# --------------------------------------------------------------------------

def _clamp(v, a, b):
    return a if v < a else b if v > b else v


def _smooth01(x):
    x = _clamp(x, 0.0, 1.0)
    return x * x * (3.0 - 2.0 * x)


def _dist(ax, ay, bx, by):
    return math.hypot(bx - ax, by - ay)


def _point_seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    ll = dx * dx + dy * dy
    if ll <= 0.0:
        return _dist(px, py, ax, ay)
    t = _clamp(((px - ax) * dx + (py - ay) * dy) / ll, 0.0, 1.0)
    return _dist(px, py, ax + t * dx, ay + t * dy)


def _max_deviation(ref_xy, dense):
    """Max distance from any reference point to the dense polyline.

    The reference points must sample the RAW polyline (not just its
    control points): Catmull-Rom interpolates its control points, so
    control-point distance alone would read ~0 even when the spline
    bulges or cuts a corner between them.
    """
    stride = max(1, len(dense) // 400)
    verts = dense[::stride]
    if verts[-1] is not dense[-1]:
        verts = verts + [dense[-1]]
    worst = 0.0
    for (rx, ry) in ref_xy:
        best = None
        for i in range(len(verts) - 1):
            d = _point_seg_dist(rx, ry,
                                verts[i][1], verts[i][2],
                                verts[i + 1][1], verts[i + 1][2])
            if best is None or d < best:
                best = d
        if best is not None and best > worst:
            worst = best
    return worst


def _interp_series(ts, vs, t):
    """Linear interpolation of vs (sampled at ts) at time t."""
    if t <= ts[0]:
        return vs[0]
    if t >= ts[-1]:
        return vs[-1]
    i = bisect.bisect_right(ts, t) - 1
    span = ts[i + 1] - ts[i]
    f = 0.0 if span <= 0 else (t - ts[i]) / span
    return vs[i] + (vs[i + 1] - vs[i]) * f


# --------------------------------------------------------------------------
# easing presets — MUST mirror the page's EASES table in index.html
# --------------------------------------------------------------------------

EASE_NAMES = ("linear", "easeOutExpo", "easeOutBack", "spring")


def _ease_value(name, u):
    """Progress multiplier E(u) for time-fraction u in [0, 1]."""
    u = _clamp(u, 0.0, 1.0)
    if name == "linear":
        return u
    if name == "easeOutExpo":
        return 1.0 if u >= 1.0 else 1.0 - 2.0 ** (-10.0 * u)
    if name == "easeOutBack":
        c1 = 1.70158
        c3 = c1 + 1.0
        v = u - 1.0
        return 1.0 + c3 * v ** 3 + c1 * v ** 2
    if name == "spring":
        # damped oscillation, normalised so E(1) is exactly 1
        raw = 1.0 - math.exp(-5.5 * u) * math.cos(9.0 * u)
        top = 1.0 - math.exp(-5.5) * math.cos(9.0)
        return raw / top
    return u


# --------------------------------------------------------------------------
# path sampling: raw-linear and Catmull-Rom, both time-parametrised
# --------------------------------------------------------------------------

def _sample_linear(px, ts, times):
    xs = [p[0] for p in px]
    ys = [p[1] for p in px]
    return [(t, _interp_series(ts, xs, t), _interp_series(ts, ys, t))
            for t in times]


def _cr(p0, p1, p2, p3, u):
    u2 = u * u
    u3 = u2 * u
    return 0.5 * ((2.0 * p1) + (-p0 + p2) * u
                  + (2.0 * p0 - 5.0 * p1 + 4.0 * p2 - p3) * u2
                  + (-p0 + 3.0 * p1 - 3.0 * p2 + p3) * u3)


def _sample_cr(px, ts, times):
    n = len(px)
    out = []
    for t in times:
        if t <= ts[0]:
            out.append((t, px[0][0], px[0][1]))
            continue
        if t >= ts[-1]:
            out.append((t, px[-1][0], px[-1][1]))
            continue
        i = bisect.bisect_right(ts, t) - 1
        i = min(i, n - 2)
        span = ts[i + 1] - ts[i]
        u = 0.0 if span <= 0 else (t - ts[i]) / span
        p0 = px[max(0, i - 1)]
        p1 = px[i]
        p2 = px[i + 1]
        p3 = px[min(n - 1, i + 2)]
        out.append((t,
                    _cr(p0[0], p1[0], p2[0], p3[0], u),
                    _cr(p0[1], p1[1], p2[1], p3[1], u)))
    return out


# --------------------------------------------------------------------------
# one motion clip
# --------------------------------------------------------------------------

def polish_clip(points, clip_a, clip_b, ease=None):
    """Polish one clip's points. Returns (new_points, info dict).

    points: [{t, x, y}] with t in seconds from the clip start (as stored
    in the project state); clip_a/clip_b are the clip's timeline range.
    ease: one of EASE_NAMES, or None/'smooth' for the standard treatment.
    """
    if ease not in EASE_NAMES:
        ease = None
    info = {"rawPoints": len(points), "skipped": None}
    if ease:
        info["ease"] = ease
    pts = sorted(points, key=lambda p: float(p.get("t", 0)))
    if len(pts) < 3:
        info["skipped"] = "fewer than 3 points"
        return points, info
    clip_len = max(0.0, float(clip_b) - float(clip_a))
    t0 = float(pts[0].get("t", 0))
    t1 = float(pts[-1].get("t", 0))
    span = t1 - t0
    if span < 0.05:
        info["skipped"] = "path spans < 0.05s"
        return points, info

    ts = [float(p.get("t", 0)) for p in pts]
    px = [(float(p.get("x", 0.5)) * STAGE_W,
           float(p.get("y", 0.5)) * STAGE_H) for p in pts]

    # -- 1. smoothing: Catmull-Rom, blended toward raw if it strays ------
    n = int(_clamp(round(span * SAMPLE_HZ) + 1, 65, 4801))
    times = [t0 + span * i / (n - 1) for i in range(n)]
    lin = _sample_linear(px, ts, times)
    spl = _sample_cr(px, ts, times)
    # reference set for the deviation budget: the raw polyline itself,
    # densely sampled, plus the original control points
    ref_xy = [(d[1], d[2]) for d in lin[::4]] + list(px)
    blend = 1.0
    dense = spl
    dev = _max_deviation(ref_xy, dense)
    while dev > MAX_DEV_PX and blend > 0.0:
        blend = round(blend - 0.2, 10)
        if blend < 0.0:
            blend = 0.0
        dense = [(times[i],
                  blend * spl[i][1] + (1.0 - blend) * lin[i][1],
                  blend * spl[i][2] + (1.0 - blend) * lin[i][2])
                 for i in range(n)]
        dev = _max_deviation(ref_xy, dense)
    info["smoothingBlend"] = blend

    xs = [d[1] for d in dense]
    ys = [d[2] for d in dense]

    # -- arc length + curvature over the smoothed curve -------------------
    seg = [0.0] * (n - 1)
    cum = [0.0] * n
    for i in range(n - 1):
        seg[i] = _dist(xs[i], ys[i], xs[i + 1], ys[i + 1])
        cum[i + 1] = cum[i] + seg[i]
    length = cum[-1]
    info["pathLengthPx"] = round(length, 1)
    if length < 1.0:
        info["skipped"] = "path length < 1px (a dot, not a route)"
        out = [{"t": round(d[0], 5),
                "x": round(d[1] / STAGE_W, 5),
                "y": round(d[2] / STAGE_H, 5)} for d in dense[::8]]
        info["polishedPoints"] = len(out)
        info["maxDeviationPx"] = round(dev, 2)
        return out, info

    # -- easing warp: the clip's chosen easing re-times the travel -------
    # position at time-fraction u = the point at arc length E(u) * length;
    # E(u) > 1 (back/spring near the end) extrapolates along the end
    # tangent, so the overshoot is real geometry that settles at E(1) = 1.
    if ease in ("easeOutExpo", "easeOutBack", "spring"):
        tx_, ty_ = xs[-1] - xs[-2], ys[-1] - ys[-2]
        tl = math.hypot(tx_, ty_)
        if tl > 1e-9:
            tx_, ty_ = tx_ / tl, ty_ / tl
        else:
            tx_, ty_ = 0.0, 0.0
        m = int(_clamp(round(span * SAMPLE_HZ) + 1, 33, 4801))
        final = []
        peak = 0.0
        for i in range(m):
            tau = t0 + span * i / (m - 1)
            u = 0.0 if span <= 0 else (tau - t0) / span
            e = _ease_value(ease, u)
            if e > peak:
                peak = e
            s = e * length
            if s <= length:
                x = _interp_series(cum, xs, s)
                y = _interp_series(cum, ys, s)
            else:
                x = xs[-1] + tx_ * (s - length)
                y = ys[-1] + ty_ * (s - length)
            final.append((tau, x, y))
        info["warpPeakProgress"] = round(peak, 3)
        info["maxDeviationPx"] = round(_max_deviation(ref_xy, final), 2)
        new_points = [{"t": round(tau, 5),
                       "x": round(_clamp(x / STAGE_W, 0.0, 1.0), 5),
                       "y": round(_clamp(y / STAGE_H, 0.0, 1.0), 5)}
                      for (tau, x, y) in final]
        info["polishedPoints"] = len(new_points)
        return new_points, info

    kappa = [0.0] * n
    for i in range(1, n - 1):
        ax, ay = xs[i] - xs[i - 1], ys[i] - ys[i - 1]
        bx, by = xs[i + 1] - xs[i], ys[i + 1] - ys[i]
        cross = ax * by - ay * bx
        dot = ax * bx + ay * by
        ang = math.atan2(abs(cross), dot)
        mean_seg = 0.5 * (seg[i - 1] + seg[i])
        kappa[i] = ang / mean_seg if mean_seg > 1e-9 else 0.0
    # smooth curvature over a small window so single samples don't spike
    win = 9
    ks = [0.0] * n
    for i in range(n):
        lo = max(0, i - win // 2)
        hi = min(n, i + win // 2 + 1)
        ks[i] = sum(kappa[lo:hi]) / (hi - lo)
    k_sorted = sorted(ks)
    k95 = k_sorted[min(n - 1, int(0.95 * n))]
    khat = [(_clamp(k / k95, 0.0, 1.0) if k95 > 1e-9 else 0.0) for k in ks]

    # -- 2. velocity shaping: curvature/start/end slowness ----------------
    # ('linear' replaces the shaping with uniform arc-length speed.)
    if ease == "linear":
        w = [1.0] * n
    else:
        w = [0.0] * n
        for i in range(n):
            s_frac = cum[i] / length
            end_ramp = _smooth01((s_frac - 0.85) / 0.15)
            start_ramp = 1.0 - _smooth01(s_frac / 0.10)
            w[i] = ((1.0 + CORNER_SLOW * khat[i])
                    * (1.0 + END_SLOW * end_ramp)
                    * (1.0 + START_SLOW * start_ramp))
    tmap = [0.0] * n
    for i in range(1, n):
        tmap[i] = tmap[i - 1] + 0.5 * (w[i - 1] + w[i]) * seg[i - 1]
    total = tmap[-1]
    tmap = [t0 + span * (v / total) for v in tmap] if total > 0 else times[:]

    # shaped curve: position as a function of (shaped) time, via arc length
    def shaped_at(tau):
        if tau <= tmap[0]:
            s = 0.0
        elif tau >= tmap[-1]:
            s = length
        else:
            i = bisect.bisect_right(tmap, tau) - 1
            span_t = tmap[i + 1] - tmap[i]
            f = 0.0 if span_t <= 0 else (tau - tmap[i]) / span_t
            s = cum[i] + (cum[i + 1] - cum[i]) * f
        x = _interp_series(cum, xs, s)
        y = _interp_series(cum, ys, s)
        return x, y

    # speed stats of the shaped base travel (before overshoot)
    m = int(_clamp(round(span * SAMPLE_HZ) + 1, 33, 4801))
    shaped = []
    speeds = []
    prev = None
    for i in range(m):
        tau = t0 + span * i / (m - 1)
        x, y = shaped_at(tau)
        shaped.append((tau, x, y))
        if prev is not None:
            speeds.append(_dist(prev[0], prev[1], x, y))
        prev = (x, y)
    if speeds:
        mean_v = sum(speeds) / len(speeds)
        if mean_v > 1e-9:
            info["cornerSpeedRatio"] = round(min(speeds) / mean_v, 3)

    # -- 3. overshoot + settle ---------------------------------------------
    fade = min(0.25, clip_len / 2.0) if clip_len > 0 else 0.25
    travel_end = min(t1, clip_len - fade) if clip_len > 0 else t1
    if travel_end < t0 + 0.5 * span:
        travel_end = t1  # too short to compress safely; don't
    fx_, fy_ = shaped[-1][1], shaped[-1][2]
    closed = _dist(shaped[0][1], shaped[0][2], fx_, fy_) < max(20.0, 0.02 * length)
    info["closedLoop"] = bool(closed)
    info["overshootPx"] = 0.0
    info["settleSec"] = 0.0

    final = shaped
    if not closed and span >= 0.3 and travel_end > t0 and not ease:
        back = min(0.12, 0.15 * span)
        bx, by = shaped_at(t1 - back)
        dx, dy = fx_ - bx, fy_ - by
        dl = math.hypot(dx, dy)
        if dl > 1e-6:
            dx, dy = dx / dl, dy / dl
            settle = _clamp(0.18 * span, 0.12, 0.45)
            settle = min(settle, max(0.05, (travel_end - t0) * 0.5))
            os_px = _clamp(0.035 * length, 6.0, 42.0)
            t_base_end = travel_end - settle
            out = []
            for i in range(m):
                tau = t0 + span * i / (m - 1)
                if tau <= t_base_end:
                    src = t0 + (tau - t0) * span / max(1e-9,
                                                       (t_base_end - t0))
                    x, y = shaped_at(min(src, t1))
                elif tau <= travel_end:
                    u = (tau - t_base_end) / settle
                    if u < 0.4:
                        bump = _smooth01(u / 0.4)
                    else:
                        bump = 1.0 - _smooth01((u - 0.4) / 0.6)
                    x = fx_ + dx * os_px * bump
                    y = fy_ + dy * os_px * bump
                else:
                    x, y = fx_, fy_
                out.append((tau, x, y))
            final = out
            info["overshootPx"] = round(os_px, 1)
            info["settleSec"] = round(settle, 3)

    info["maxDeviationPx"] = round(_max_deviation(ref_xy, final), 2)
    new_points = [{"t": round(tau, 5),
                   "x": round(_clamp(x / STAGE_W, 0.0, 1.0), 5),
                   "y": round(_clamp(y / STAGE_H, 0.0, 1.0), 5)}
                  for (tau, x, y) in final]
    info["polishedPoints"] = len(new_points)
    return new_points, info


# --------------------------------------------------------------------------
# whole state
# --------------------------------------------------------------------------

def polish_state(state):
    """Return (polished_state, summary). The input is never mutated.

    Polishes the word's motion track and, with the same treatment, any
    per-element motion paths (elements[].motions[]) — recorded paths
    are direction, wherever they live.
    """
    out = copy.deepcopy(state)
    summary = {"motionClips": [], "clipsPolished": 0}

    def _do(clip, scope):
        pts, info = polish_clip(clip.get("points", []),
                                clip.get("a", 0), clip.get("b", 0),
                                clip.get("ease"))
        clip["points"] = pts
        # the easing is now baked into the points; drop the field so the
        # page does not warp the already-warped path a second time
        clip.pop("ease", None)
        info["range"] = {"a": clip.get("a"), "b": clip.get("b")}
        info["scope"] = scope
        summary["motionClips"].append(info)
        if not info.get("skipped"):
            summary["clipsPolished"] += 1

    for clip in out.get("motion", []) or []:
        _do(clip, "word")
    for el in out.get("elements", []) or []:
        for clip in el.get("motions", []) or []:
            _do(clip, "element:%s" % el.get("id", "?"))
    return out, summary
