#!/usr/bin/env python3
"""
MOTIQ audio analysis — waveform envelope + beat/onset markers.

Decodes any audio file with ffmpeg to mono s16le and works on the
samples with the Python standard library only (no numpy / librosa):

- `peaks`: max-abs envelope, one value per bucket at `rate`
  buckets/second (default 50), normalised so the loudest bucket is
  1.0 and rounded to 3 decimals — compact enough to live inside the
  project JSON (`audio.peaks`), which is what the page draws as the
  timeline waveform and what audio-reactive elements read.
- `beats`: onset times in seconds. A fine RMS envelope (200
  buckets/s) is differenced (spectral-flux-lite); local maxima above
  an adaptive threshold (median + 4x MAD, floored at 12% of the max
  flux), at least 0.12 s apart, become beats.

Both are pure functions of the audio file: same file in, same
analysis out. The page and the deterministic renderer evaluate
reactivity from these stored arrays only — never from live audio.

CLI:
    python3 audio_analysis.py TRACK.wav [-o analysis.json] [--rate 50]
"""

import array
import json
import subprocess
import sys

DECODE_SR = 22050
FINE_RATE = 200          # buckets/s for the onset envelope
MIN_BEAT_GAP = 0.12      # seconds between accepted beats


def _decode(path):
    proc = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path,
         "-ac", "1", "-ar", str(DECODE_SR), "-f", "s16le", "-"],
        capture_output=True, timeout=300)
    if proc.returncode != 0:
        raise RuntimeError("ffmpeg could not decode %s: %s"
                           % (path, proc.stderr.decode("utf-8", "replace")
                              .strip().splitlines()[-1:]
                              and proc.stderr.decode("utf-8", "replace")
                              .strip().splitlines()[-1] or "?"))
    samples = array.array("h")
    samples.frombytes(proc.stdout)
    if sys.byteorder == "big":
        samples.byteswap()
    return samples


def _envelope(samples, rate, mode):
    """One value per 1/rate-second bucket: max-abs or RMS."""
    per = max(1, int(round(DECODE_SR / rate)))
    out = []
    for i in range(0, len(samples), per):
        chunk = samples[i:i + per]
        if not chunk:
            break
        if mode == "rms":
            out.append((sum(s * s for s in chunk) / len(chunk)) ** 0.5)
        else:
            out.append(max(abs(s) for s in chunk))
    return out


def _median(xs):
    ys = sorted(xs)
    n = len(ys)
    return ys[n // 2] if n % 2 else (ys[n // 2 - 1] + ys[n // 2]) / 2.0


def _beats(samples):
    env = _envelope(samples, FINE_RATE, "rms")
    if len(env) < 3:
        return []
    flux = [0.0] + [max(0.0, env[i] - env[i - 1])
                    for i in range(1, len(env))]
    med = _median(flux)
    mad = _median([abs(f - med) for f in flux]) or 1.0
    thr = max(med + 4 * mad, 0.12 * max(flux))
    beats = []
    last = -1e9
    for i in range(1, len(flux) - 1):
        if flux[i] < thr or flux[i] < flux[i - 1] or flux[i] < flux[i + 1]:
            continue
        t = (i + 0.5) / FINE_RATE
        if t - last < MIN_BEAT_GAP:
            if flux[i] > flux[int(last * FINE_RATE)]:
                beats[-1] = t
                last = t
            continue
        beats.append(t)
        last = t
    return [round(b, 3) for b in beats]


def analyze(path, rate=50):
    """Return {duration, rate, peaks, beats} for an audio file."""
    rate = max(5, min(100, int(rate)))
    samples = _decode(path)
    if not samples:
        raise RuntimeError("%s decoded to no samples" % path)
    raw = _envelope(samples, rate, "peak")
    top = max(raw) or 1
    peaks = [round(v / top, 3) for v in raw]
    return {
        "duration": round(len(samples) / DECODE_SR, 3),
        "rate": rate,
        "peaks": peaks,
        "beats": _beats(samples),
    }


def main(argv):
    args = [a for a in argv[1:] if not a.startswith("-")]
    rate = 50
    out_path = None
    i = 1
    while i < len(argv):
        if argv[i] == "--rate":
            rate = int(argv[i + 1]); i += 2
        elif argv[i] == "-o":
            out_path = argv[i + 1]; i += 2
        else:
            i += 1
    if not args:
        print(__doc__)
        return 2
    result = analyze(args[0], rate=rate)
    if out_path:
        with open(out_path, "w") as fh:
            json.dump(result, fh, indent=2)
        print("wrote %s (%d peaks @ %d/s, %d beats)"
              % (out_path, len(result["peaks"]), result["rate"],
                 len(result["beats"])))
    else:
        print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
