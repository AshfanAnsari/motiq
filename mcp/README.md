# MOTIQ MCP Server

The control layer for **MOTIQ** (the prompt-to-motion playground in
`../index.html`). It exposes MOTIQ as **40 MCP tools** so any MCP client —
or Jarvis, driving it as a stdio subprocess — can build motion pieces by
calling tools instead of clicking: set the word, lay down backgrounds,
record motion paths, clip effects onto ranges, play, screenshot, export
the project as a **motion file**, and render that file to a finished MP4.

**Render doctrine (user, 2026-11-15): no screen recording.** Renders are
file-based — the project state JSON is the motion file, a polish pass
adds the motion-graphics feel the user's raw direction doesn't carry,
and a virtual clock steps the page frame-by-frame at exactly 90 or
120 fps. See "Rendering" below.

```
MCP client ──JSON-RPC 2.0 / stdio──▶ server.py ──Playwright──▶ Chromium
                                                              └─▶ window.__motiq
```

- **Protocol:** MCP over stdio, newline-delimited JSON-RPC 2.0. The
  handshake (`initialize`, `notifications/initialized`, `ping`,
  `tools/list`, `tools/call`) is hand-rolled on the Python 3 standard
  library — no MCP SDK, no pip installs.
- **Page side:** one persistent headless Chromium (Playwright, system
  python3) holds the MOTIQ page for the server's whole lifetime. The page
  is served by a tiny static server the MCP server starts itself on an
  ephemeral localhost port. Before driving anything, the server asserts
  the page title contains "MOTIQ" and that `window.__motiq` exists.
- **Contract:** every tool maps onto the `window.__motiq` API documented
  in [`../API.md`](../API.md). Times are seconds (floats); positions are
  normalised 0–1 relative to the stage frame.

## Start it

```bash
cd ~/workspace/web-projects/motion-playground/mcp
python3 server.py
```

That's the whole setup — it speaks on stdin/stdout and logs to stderr.
For an MCP client config (Claude Desktop / Claude Code style):

```json
{
  "mcpServers": {
    "motiq": {
      "command": "python3",
      "args": ["/home/hatch/workspace/web-projects/motion-playground/mcp/server.py"]
    }
  }
}
```

Requirements already present on this machine: python3 + Playwright +
Chromium, and `ffmpeg`/`ffprobe` (for the render tools).

## Tools

| Tool | Arguments | What it does |
|---|---|---|
| `motiq_status` | — | Page open? + project summary (word, theme, type, duration, selection, clip counts, playing, playhead). |
| `motiq_open` | `url?`, `reload?` | Open MOTIQ (local playground by default; pass `url` for the live site). No-op if already open unless `reload`. |
| `motiq_set_word` | `text` | Replace the stage word (max 14 chars). |
| `motiq_run` | `command` | Natural-language prompt, exactly like typing it. Commands chain (`"bounce then change the word to ASHFAN"`, `"change the word motion to Ashfan after the bounce"`) and control elements (`"bounce the circle"`, `"move it up"`). |
| `motiq_add_word_clip` | `text`, `time?` / `range?` | Word clip: the stage word becomes `text` at that time, until the next word clip. |
| `motiq_apply_element_effect` | `id`, `name` | Fire an effect on an element now. |
| `motiq_add_element_effect_clip` | `id`, `name`, `range` | FX clip that fires on an element during playback. |
| `motiq_apply_effect` | `name`, `range?` | Fire an effect now, or add it as an FX clip on `range`. Clippable: `bounce, melt, explode, spin, wave, shake, drop, rise, flip, swing, zoom, stretch, blur, glitch, typewriter, scramble`. State: `italics, upright, big, small, slow, fast, neon, plain, rainbow, color, reset`. |
| `motiq_set_theme` | `name` | `midnight` \| `bone` \| `forest` \| `cobalt`. |
| `motiq_set_type` | `name` | `grotesk` \| `serif` \| `mono`. |
| `motiq_set_duration` | `seconds` | Timeline length; **the page clamps to 5–30** (asking for 4 yields 5). Returns status. |
| `motiq_select_range` | `a?`, `b?` | Select a range (order-insensitive); omit both to clear. |
| `motiq_set_background` | `spec`, `range?` | `spec = {kind: theme\|color\|glass\|image, value?}` — `value` is a CSS colour for `color`, a data URL for `image`. Default range: selection, else whole timeline. Overlaps are replaced. |
| `motiq_add_element` | `spec` | Add an element, returns its `id`. `spec = {kind: image\|text\|shape\|icon\|path, src, text, shape: circle\|rect, color, x, y, scale, depth: back\|mid\|front, a, b}` — plus any element field from API.md (radius, fill, shadow, blur, wrap, align, leading, keys, glyph, the polish-wave fields: masks, blend, backdropBlur, d/d2, onPath…, and the motion-wave fields: wiggle, loop, follow — keys may carry bezier-array eases and `vel: true`), passed straight through. |
| `motiq_update_element` | `id`, `patch` | Patch any of `x, y, scale, depth, a, b, text, color, src, shape` and the same extended fields (null clears fill/shadow/wrap/keys/masks/blend/onPath/wiggle/loop/follow). |
| `motiq_remove_element` | `id` | Remove an element. |
| `motiq_record_path` | `points`, `range` | Store `points = [{t, x, y}]` (t from clip start, x/y 0–1) as the motion clip for `range`; replaces a clip on the exact same range. |
| `motiq_add_effect_clip` | `name`, `range` | Add an FX clip without firing it; during playback it fires on entry, over any motion underneath. |
| `motiq_remove_clip` | `track`, `index` | Tracks: `bg` \| `motion` (`mo`) \| `fx` \| `words` (`wd`) \| `elements` (`el`); indexes follow `motiq_get_state` order. |
| `motiq_play` / `motiq_pause` / `motiq_stop` | — | Transport. `stop` also rewinds to 0. |
| `motiq_seek` | `time` | Move the playhead; background, motion offset and element visibility apply for that time. |
| `motiq_get_state` | — | Full project JSON (schema in `../API.md`). |
| `motiq_load_state` | `state` | Replace the whole project with a state object. |
| `motiq_screenshot` | `path`, `full?` | PNG of the stage frame (default) or the full viewport. |
| `motiq_export_project` | `path` | Write the current project state — the **motion file** — to a JSON file on disk. |
| `motiq_render` | `output`, `fps?` (90\|120, default 120), `scale?` (default 1; 1.5 = true 1920×1080), `blur?` (0–6 sub-frames, default 0), `audio?` (default true), `keep_frames_dir?` | Render the current project (exported internally) through the file-based lane below. Returns frames, verified ffprobe facts, the polish summary and probes. |
| `motiq_render_file` | `path`, `output`, `fps?`, `scale?`, `blur?`, `audio?`, `keep_frames_dir?` | Render a motion file from disk through the same lane. Does not need `motiq_open`. |
| `motiq_analyze_audio` | `path`, `rate?` (5–100, default 50), `output?` | Analyze an audio file into `{duration, rate, peaks[], beats[]}` (ffmpeg decode + stdlib onset detection, `audio_analysis.py`). Optionally writes the analysis JSON. |
| `motiq_set_audio` | `spec` (or null) | Set/clear the current project's audio track via the page API: `spec = {src, name?, offset?, rate?, peaks?, beats?}` (peaks/beats from `motiq_analyze_audio`). Returns the sanitized spec the page stored. |
| `motiq_import_timing` | `path`, `output`, `style?` (captions\|display), `accent?`, `theme?`, `tail?`, `gap?` | Convert a word/line timing map (whisper-style JSON) into a MOTIQ motion file: one caption element + one `lyrichl` clip per line, background cuts on line boundaries. Also a CLI: `python3 timing_import.py timing.json -o project.motiq.json`. |
| `motiq_render_preview` | `output` | **PREVIEW ONLY** — the old real-time CDP screencast (~25 fps, variable). Not polished, not frame-exact; never present it as a finished render. |
| `motiq_save_component` | `name`, `ids?` | Save a named group of elements (full state + their targeted FX clips, rings, fonts) from the current project into the component library `../components/<name>.json`. `ids` omitted = elements overlapping the selection, else all. |
| `motiq_instantiate_component` | `name`, `at?`, `dx?`, `dy?` | Instantiate a library component into the current project: fresh element ids, all internal references (follow leaders, FX targets, pulse targets, rings) remapped to the new instances. Returns the id map. |
| `motiq_list_components` | — | List the component library (name, element count, saved `t0`, file). |
| `motiq_save_template` | `name`, `range?`, `title?` | Save the current project — or a time-range slice of it, re-based to 0 — as a scene template in `../templates/<name>.json`. |
| `motiq_new_from_template` | `name`, `title?`, `duration?` | Create a new project from a library template in one call (its state replaces the current project), with title/duration overrides. Returns project status. |
| `motiq_list_templates` | — | List the template library (name, title, duration, element count, file). |

Ranges are always `{"a": <start-sec>, "b": <end-sec>}`.

### Rendering: motion file → polish → deterministic frames

`motiq_render` and `motiq_render_file` are the real render lane. There
is **no screen recording and no real-time playback anywhere in it**:

1. **Motion file.** The input is a project state JSON (from
   `motiq_export_project`, or the control page's current state for
   `motiq_render`). Rendering never depends on how fast this VM happens
   to play anything.
2. **Polish pass** (`motiq_polish.py`, pure Python, deterministic) —
   the user's recorded path is treated as *direction only*:
   - **Smoothing:** each motion clip is resampled through a Catmull-Rom
     spline (240 samples/s), removing hand jitter. If the spline would
     stray more than **8% of stage width (102.4 px)** from the raw
     polyline, it is blended back toward the raw path until it fits —
     the route is never redrawn. The measured max deviation is reported
     per clip.
   - **Velocity shaping:** travel is re-timed by path curvature — the
     word decelerates into direction changes and into the end of the
     path, accelerates out of them (test project: corner speed ≈ 0.41×
     mean speed). Total clip duration is preserved exactly.
   - **Overshoot + settle:** the word overshoots ≈3.5% of path length
     past the final point and eases back onto it, timed to finish
     before the page engine's own edge fade releases it to centre.
     Skipped for closed loops.
   The result returns a per-clip polish summary (points in/out, blend,
   max deviation, overshoot, settle, corner speed ratio).
3. **Deterministic frame-stepped render.** The polished state is loaded
   into a fresh page whose `requestAnimationFrame`, `performance.now`
   and `Date.now` are replaced by a **virtual clock** (init script,
   installed before any page script — GSAP included), and whose
   `Math.random` is a seeded PRNG (several effects draw random values).
   The renderer steps the clock by exactly `1/fps`; output frame *i* is
   timeline *t = i/fps* for the playback engine and every GSAP tween
   alike. CSS animations (the glass gradient's pan) are paused and
   their `currentTime` is set explicitly each frame. The stage is
   fitted to exactly **1280×720** and every frame is cropped to it.
   (Stage size is overridable per server run via the `MOTIQ_RENDER_W` /
   `MOTIQ_RENDER_H` environment variables, e.g. 1920×1080.) Portrait
   projects (`"stage": "portrait"`) fit to **720×1280** instead. Both
   render tools accept `scale` (default 1): the capture is
   re-rasterised at that factor — scale 1.5 is a true 1920×1080 (or
   1080×1920 portrait), not an upscale. Element `keys` are exempt
   from the polish pass (authoritative; see API.md).
   **Motion blur** (`blur` 2–6): the clock steps in sub-frame
   increments and every sub-frame is captured; the encoder averages
   each trailing group with ffmpeg `tmix`, so fast elements smear
   instead of strobing. `blur: 0` keeps the exact pre-blur path.
4. **Post finish + encode + verify.** When the project carries a
   `post` chain (grade / bloom / grain — see `../API.md`), the encode
   applies it after the scale (and after `tmix` on the blur path):
   grade via `exposure`/`eq`/`colorbalance`, bloom via a
   split → threshold (`lutrgb`) → `gblur` → screen-`blend` graph,
   grain via temporal `noise`. Filter strings are built only from
   clamped floats (the state is data, never filter text). With no
   post, the encode command is byte-identical to the pre-polish
   lane. Then ffmpeg H.264, yuv420p, **CRF 17**, the chosen fps,
   `+faststart`; the result is ffprobe-verified (frame count =
   round(duration × fps) ± 2, duration, codec, size) and reports the
   effective chain under `post`. When the project carries an audio
   track and the render's `audio` option is on (the default), one
   more pass muxes the file in as AAC (video stream copied
   bit-exact; see the Audio wave note below) and the result reports
   it under `audio`.

**Determinism is tested, not assumed:** rendering the same motion file
twice produced byte-identical frames at every sampled index (0, 72,
150, 300, 450, 599 of 600 — including a frame inside the glass
segment), and byte-identical MP4s. The post chain preserves this:
every filter in it is a pure function of the input frames (the
temporal `noise` grain included — two encodes of the same frames are
byte-identical), and the polish-wave proof re-verified it end-to-end
by rendering the same post-carrying project twice to identical MD5s.

**Polish wave (2026-11-16):** masks & reveals (timed clip-paths on
elements), SVG `path` elements with stroke draw-on + command-matched
morphs, text-on-a-path (arc / line, canvas-measured), per-element
blend modes, true glass (`backdropBlur` — the render context disables
the page's grade preview so frames are graded once, by the encode),
and the project `post` chain above. Element-as-matte was scoped out:
neither the DOM runtime nor the screenshot renderer can composite one
live element's alpha over another. Proofs (one deterministic 90 fps
render per capability + the post before/after pair + a byte-identity
double render) live in
`~/workspace/design-studies/motiq-polish-wave/proof/`.

**Audio wave (2026-11-16):** a project may carry one audio track
(`audio: {src, name?, offset?, rate, peaks[], beats[]}`). The
analysis is computed once by `motiq_analyze_audio`
(`audio_analysis.py` — ffmpeg decode to mono s16le, max-abs
envelope at `rate` buckets/s, onset beats from an RMS-flux
detector; stdlib only) and stored IN the project, so the Studio
timeline's AU lane draws the waveform + beat markers from the
stored arrays and audio-reactive elements evaluate as a pure
function of the playhead over the same arrays — page and renderer
agree exactly, neither decodes audio live. Elements gain
`react: {prop, gain, smooth?, source}` (`scale` / `opacity` / `y`
/ `glow`; `env` or `beat` source) — see `../API.md` for the
composition order. The page plays the file for preview only, in
sync with the transport; the render tools mux it into the MP4 in
a separate ffmpeg pass after the encode (AAC, at the track's
offset, video duration governing — padded/trimmed, never
`-shortest`), copying the video stream bit-exact, so silent
renders stay byte-identical. The polish pass passes `audio` and
`react` through untouched (it deep-copies and only rewrites
motion-path points). Proofs (the beat-grid fixture + its analysis,
the page probe with the numeric beat-lock table, a reactive 90 fps
render with muxed AAC, the determinism double render, and a
pre/post-change baseline pair proving the silent lane unchanged)
live in `~/workspace/design-studies/motiq-audio-wave/proof/`.

**Motion wave (2026-11-16):** per-key custom easing curves +
velocity continuity, and procedural secondary motion — all evaluated
in the page (the renderer steps the page, so no server change was
needed and the polish pass passes every new field through
untouched). A key's `ease` may be a cubic-bezier array
`[x1, y1, x2, y2]` anywhere the destination-ease convention runs
(element keys, orbit keys, camera keys, tilt/rot clips, masks), and
a destination key may carry `vel: true` for a Catmull-Rom segment
through its neighbours — the same spline `motiq_polish.py` applies
to recorded paths — so chained key moves no longer stop at the
joint (measured: 0.016 px/frame into the joint with preset eases vs
≈2.3 px/frame held through it with `vel`). Elements gain `wiggle`
(seeded position/rotation oscillation), `loop` (replay the keys
span / motion path n times in its window, repeat or ping-pong) and
`follow` (copy a leader element's authored motion at a lag) — see
`../API.md`. Proofs (one deterministic 90 fps render per capability,
the preset-vs-vel stutter pair with its step-size measurement, a
byte-identity double render, and a legacy-project byte-identity
render against the pre-wave page) live in
`~/workspace/design-studies/motiq-motion-wave/proof/`.

**Speed wave (2026-11-16):** reusable components + scene
templates — a scene built once is reused in one call. The page
owns the semantics (`saveComponent` / `instantiateComponent` /
`extractTemplate` / `applyTemplate` in `../API.md`); the server
owns two library folders beside the page, in the fonts/ + audio/
asset pattern: `../components/<slug>.json` (a named group of
elements — full state, their targeted FX clips, rings, font
entries) and `../templates/<slug>.json` (`{kind, name, title,
state}` wrappers around a whole project state or a re-based
time-range slice). Instantiation assigns every element a fresh id
and remaps follow leaders, FX targets, cursor-pulse targets and
ring membership to the new instances; references pointing outside
the component are dropped, never left dangling. The prompt bar
understands *"insert the \<name\> component at 3s"* (it fetches
the library file from beside the page). The library ships with
the **nexora-cards** component (NEXORA's 38 card elements) and
three starter templates extracted from real projects:
**feature-cards** (NEXORA scene 4), **title-card** (NEXORA's
brand finale) and **caption-lower-third** (a timing-importer
captions project). Proofs (component saved from NEXORA and
instantiated into do-it-better-v2, rendered deterministically
twice to identical MD5s; a template created in one call and
rendered; a follow-integrity probe showing the follower tracking
the NEW leader instance to <0.001 px; the pre/post-wave legacy
baseline pair) live in
`~/workspace/design-studies/motiq-speed-wave/proof/`. This
completes the five-wave line (Ugoki, Polish, Motion, Audio,
Speed).

**Speed on this VM (honest):** software rendering costs ≈0.5 s per
frame. A 5 s piece takes **≈5.5 min at 120 fps** (600 frames) and
**≈4–6 min at 90 fps** (450 frames). Budget MCP timeouts accordingly
(≥1500 s is comfortable).

## Example session (copy-paste)

Feed these lines to the server's stdin, one JSON object per line; read one
JSON response per request from stdout.

```json
{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2024-11-05","capabilities":{},"clientInfo":{"name":"manual","version":"1.0"}}}
{"jsonrpc":"2.0","method":"notifications/initialized"}
{"jsonrpc":"2.0","id":2,"method":"tools/call","params":{"name":"motiq_open","arguments":{}}}
{"jsonrpc":"2.0","id":3,"method":"tools/call","params":{"name":"motiq_set_word","arguments":{"text":"SPARK"}}}
{"jsonrpc":"2.0","id":4,"method":"tools/call","params":{"name":"motiq_set_background","arguments":{"spec":{"kind":"glass"},"range":{"a":2,"b":4}}}}
{"jsonrpc":"2.0","id":5,"method":"tools/call","params":{"name":"motiq_record_path","arguments":{"points":[{"t":0,"x":0.5,"y":0.35},{"t":1,"x":0.5,"y":0.75},{"t":2,"x":0.82,"y":0.75}],"range":{"a":0,"b":2}}}}
{"jsonrpc":"2.0","id":6,"method":"tools/call","params":{"name":"motiq_add_effect_clip","arguments":{"name":"bounce","range":{"a":0,"b":2}}}}
{"jsonrpc":"2.0","id":7,"method":"tools/call","params":{"name":"motiq_get_state","arguments":{}}}
{"jsonrpc":"2.0","id":8,"method":"tools/call","params":{"name":"motiq_play","arguments":{}}}
{"jsonrpc":"2.0","id":9,"method":"tools/call","params":{"name":"motiq_render","arguments":{"output":"/tmp/spark.mp4"}}}
```

Tool results come back as standard MCP `content: [{type: "text", text:
"<json>"}]` with `isError` set on failure.

## Proof

`test_session.py` runs the full sequence above (plus `ping`, `tools/list`
and a screenshot) against a freshly spawned server and asserts the state
at each step:

```bash
python3 test_session.py   # exit 0 = all steps passed
```

Last run: **18/18 steps passed**, 24 tools listed. Re-verified 2026-11-15 after the word/element update: **30 tools listed**; every functional step passed again (the deterministic render step is the known multi-minute one on this VM), and the three new tools (`motiq_add_word_clip`, `motiq_apply_element_effect`, `motiq_add_element_effect_clip`) were probe-tested end-to-end against the live page API. Re-verified 2026-11-16 after the speed wave: **18/18 steps passed, 40 tools listed**. Artefacts:
`test-transcript.json` (every request/response + ffprobe output),
`test-shot.png` (SPARK mid-bounce, displaced along the recorded L-path),
`test-render.mp4` (H.264, 608×342, 123 frames @ 24.6 fps, exactly
5.000 s, 177,781 bytes).

`test_render.py` proves the render lane end-to-end — builds the SPARK
project (glass 2–4 s, L-path motion 0–2 s, bounce clip 0–2 s, 5 s),
exports the motion file, renders it at 120 fps and 90 fps, and runs the
determinism double-render (file path vs current-state path):

```bash
python3 test_render.py   # exit 0 = all checks passed (~17 min on this VM)
```

Last run: **19/19 checks passed.** Artefacts: `test-project.motiq.json`
(the motion file), `test-render-120.mp4` (600 frames, 120 fps,
1280×720, exactly 5.000 s, 1,000,738 bytes), `test-render-90.mp4`
(450 frames, 90 fps, 1280×720, 5.000 s), `test-mid-effect.png` (frame
at t = 0.6 s — bounce mid-flight, word displaced along the polished
path), `test-render-report.json` (polish summary: max deviation
7.58 px against the 102.4 px budget, overshoot 24.6 px, corner speed
ratio 0.405; probe: word displaced 271.9 px at the FX midpoint;
determinism hashes; wall times). After the word-clip/element-effect
merge (server v1.2.0, 30 tools) and a `fitFrame` change in the page
(a 6 px inset — the renderer's stage-fit now targets it), determinism
was **re-verified on the current build**: two more 90 fps renders of
the same motion file, all sampled frames and both MP4s byte-identical,
stage exactly 1280×720 (see `postMergeRecheck` in
`test-render-report.json`; `test-render-90.mp4` and
`test-mid-effect.png` are from that build).

## Contract notes

- The page API behaved **exactly as `API.md` documents** during testing —
  no adapter shims were needed in the server.
- `setDuration`'s 5–30 s clamp is documented in `API.md` and confirmed
  live: `motiq_set_duration(4)` results in a 5 s timeline.
- `addElement`'s return value (the new element id) is passed through by
  `motiq_add_element`, as documented.
