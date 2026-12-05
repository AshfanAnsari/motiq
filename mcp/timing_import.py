#!/usr/bin/env python3
"""
MOTIQ timing-map importer — the Ugoki-wave "one file drives everything"
converter.

Takes a word/line timing JSON (whisper-style) and generates a complete
MOTIQ project (the motion file) whose timeline is built FROM the
timings:

  * one caption text element per line, visible exactly [start, end];
  * one `lyrichl` FX clip per line, targeted at that line's element —
    the word-highlight activation stretches across the line's real
    duration, so the highlight pace IS the timing file;
  * one background segment per line (alternating dark shades) — the
    segment boundaries are hard cuts on the line boundaries;
  * the stage word is hidden (ui.wordColor = 'transparent', the
    product's own mechanism) so the captions own the frame.

Change one line in the timing file, re-run the importer, and the whole
sequence re-renders differently — that is the property this proves.

Input shapes accepted:
  {"segments": [{"start": 0.0, "end": 2.4, "text": "...",
                 "words": [{"word": "...", "start": 0.0, "end": 0.4},
                            ...]},
                ...],
   "duration": 20.0}                      # duration optional
  {"words": [{"word": ..., "start": ..., "end": ...}, ...]}
      — flat word list; lines are split on pauses > --gap seconds.
  Segments without word timings are fine: the line still lands on its
  [start, end]; the highlight distributes across the line's span.

CLI:
  python3 timing_import.py timing.json -o project.motiq.json
      [--style captions|display] [--accent '#ff7d1f'] [--theme midnight]
      [--tail 1.2] [--gap 0.7]

Pure stdlib, fully deterministic: same input -> same project, byte
for byte (element ids are sequential, no clocks, no randomness).
"""

import argparse
import json
import math
import sys

MAX_DURATION = 30.0          # the page clamps timelines to 5-30s
MIN_DURATION = 5.0
BG_SHADES = ("#0c0c11", "#12101a", "#0e0d13", "#100e18")


def _f(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def _lines_from_words(words, gap):
    """Group a flat word list into lines on pauses > gap seconds."""
    lines = []
    cur = []
    for w in words:
        if cur and _f(w.get("start")) - _f(cur[-1].get("end")) > gap:
            lines.append(cur)
            cur = []
        cur.append(w)
    if cur:
        lines.append(cur)
    out = []
    for ws in lines:
        out.append({
            "start": _f(ws[0].get("start")),
            "end": _f(ws[-1].get("end")),
            "text": " ".join(str(w.get("word", "")).strip() for w in ws),
            "words": ws,
        })
    return out


def extract_lines(timing, gap=0.7):
    """Normalise any accepted input shape to a list of line dicts."""
    if not isinstance(timing, dict):
        raise ValueError("timing file must be a JSON object")
    lines = []
    segs = timing.get("segments")
    if isinstance(segs, list) and segs:
        for s in segs:
            if not isinstance(s, dict):
                continue
            text = str(s.get("text") or "").strip()
            words = s.get("words") if isinstance(s.get("words"), list) else []
            if not text and words:
                text = " ".join(str(w.get("word", "")).strip() for w in words)
            if not text:
                continue
            start = _f(s.get("start"))
            end = _f(s.get("end"), start)
            if words:
                start = min(start, _f(words[0].get("start"), start))
                end = max(end, _f(words[-1].get("end"), end))
            if end <= start:
                end = start + 0.4
            lines.append({"start": start, "end": end, "text": text,
                          "words": words})
    elif isinstance(timing.get("words"), list) and timing["words"]:
        lines = _lines_from_words(timing["words"], gap)
    elif isinstance(timing.get("lines"), list) and timing["lines"]:
        for s in timing["lines"]:
            if not isinstance(s, dict):
                continue
            text = str(s.get("text") or "").strip()
            if not text:
                continue
            start = _f(s.get("start"))
            end = _f(s.get("end"), start + 0.4)
            if end <= start:
                end = start + 0.4
            lines.append({"start": start, "end": end, "text": text,
                          "words": s.get("words") or []})
    if not lines:
        raise ValueError("no timed lines found in the timing file "
                         "(need segments[], words[] or lines[])")
    lines.sort(key=lambda L: L["start"])
    return lines


def build_project(timing, style="captions", accent="#ff7d1f",
                  theme="midnight", tail=1.2, gap=0.7):
    """Return (project_dict, report_dict). Deterministic."""
    lines = extract_lines(timing, gap=gap)
    last_end = max(L["end"] for L in lines)
    declared = _f(timing.get("duration"), 0.0)
    raw_duration = max(last_end + max(0.0, tail), declared)
    duration = round(min(MAX_DURATION, max(MIN_DURATION, raw_duration)), 3)
    truncated = raw_duration > MAX_DURATION + 1e-9

    kept, dropped = [], 0
    for L in lines:
        if L["start"] >= duration:
            dropped += 1
            continue
        kept.append({
            "start": round(L["start"], 3),
            "end": round(min(L["end"], duration), 3),
            "text": L["text"],
            "nWords": max(1, len(L["text"].split())),
        })

    display = style == "display"
    elements, fx, bg = [], [], []
    for i, L in enumerate(kept):
        el_id = "el%d" % (i + 1)
        elements.append({
            "id": el_id,
            "kind": "text",
            "text": L["text"],
            "src": "",
            "shape": "circle",
            "color": "#f5f2ea",
            "x": 0.5,
            "y": 0.52 if display else 0.78,
            "scale": 2.1 if display else 1.15,
            "depth": "front",
            "a": L["start"],
            "b": L["end"],
            "motions": [],
            "wrap": 1080 if display else 980,
            "align": "center",
            "leading": 1.25,
            "weight": 800 if display else 700,
        })
        clip = {"a": L["start"], "b": L["end"], "name": "lyrichl",
                "target": el_id}
        if accent:
            clip["accent"] = accent
        fx.append(clip)
        bg.append({"a": L["start"], "b": L["end"], "kind": "color",
                   "value": BG_SHADES[i % len(BG_SHADES)]})
    # cover any tail after the last line with the final shade
    if kept and kept[-1]["end"] < duration:
        bg.append({"a": kept[-1]["end"], "b": duration, "kind": "color",
                   "value": BG_SHADES[(len(kept) - 1) % len(BG_SHADES)]})
    # cover any head gap before the first line
    if kept and kept[0]["start"] > 0:
        bg.insert(0, {"a": 0, "b": kept[0]["start"], "kind": "color",
                      "value": BG_SHADES[0]})

    project = {
        "version": 3,
        "word": "LYRICS",
        "theme": theme,
        "type": "grotesk",
        "duration": duration,
        "stage": "portrait" if display else "landscape",
        "selection": None,
        "bg": bg,
        "motion": [],
        "fx": fx,
        "words": [],
        "elements": elements,
        "camera": [],
        "rings": [],
        "ringClips": [],
        "fonts": [],
        "ui": {"italic": False, "scale": 1, "speed": 1, "neon": False,
               "rainbow": False, "colorIdx": -1,
               "wordColor": "transparent", "wordShadow": None,
               "wordPos": {"x": 0, "y": 0}},
    }
    report = {
        "lines": len(kept),
        "droppedLines": dropped,
        "truncatedTo30s": truncated,
        "duration": duration,
        "style": style,
        "firstLineAt": kept[0]["start"] if kept else None,
        "lastLineEnds": kept[-1]["end"] if kept else None,
    }
    return project, report


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Convert a word/line timing JSON into a MOTIQ "
                    "project (motion file) driven by the timings.")
    ap.add_argument("input", help="timing JSON (whisper-style)")
    ap.add_argument("-o", "--output", required=True,
                    help="project file to write (.motiq.json)")
    ap.add_argument("--style", choices=["captions", "display"],
                    default="captions",
                    help="captions = lower-third lines (landscape); "
                         "display = big centre lines (portrait)")
    ap.add_argument("--accent", default="#ff7d1f",
                    help="highlight accent colour")
    ap.add_argument("--theme", default="midnight")
    ap.add_argument("--tail", type=float, default=1.2,
                    help="seconds of tail after the last line")
    ap.add_argument("--gap", type=float, default=0.7,
                    help="pause (s) that splits lines in a flat "
                         "words[] input")
    args = ap.parse_args(argv)

    with open(args.input) as fh:
        timing = json.load(fh)
    project, report = build_project(
        timing, style=args.style, accent=args.accent, theme=args.theme,
        tail=args.tail, gap=args.gap)
    with open(args.output, "w") as fh:
        json.dump(project, fh, indent=2)
    report["output"] = args.output
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
