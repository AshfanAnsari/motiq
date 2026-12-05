# MOTIQ Studio — Control API

MOTIQ exposes a complete control surface at `window.__motiq`. Every action the
UI can perform is callable through this object, which makes the page drivable
by an MCP bridge, a test harness, or any script running in the page context.

All times are in **seconds** (floats). Positions are **normalised 0–1**
relative to the stage frame (x: left→right, y: top→bottom, element positions
refer to the element's centre).

---

## Methods

### Word, theme, type
| Call | Effect |
|---|---|
| `setWord(text)` | Replace the stage word (letters rebuilt, max 14 chars). This sets the **base word**; timeline word clips (below) override it while the playhead is past their start. |
| `addWordClip(text, timeOrRange, opts?)` / `setWordAt(...)` | Add a **word clip**: at that time the stage word becomes `text` and stays until the next word clip. Accepts a time in seconds, a `{a, b}` range (uses `a`), the selected range, or the playhead. `opts.progressive` + `opts.end`: the letters **convert one by one** from the previous word, completing at `end` — the timeline form of prompts like *"bounce and change the letters to ASHFAN one by one while bouncing"*, which the prompt bar also understands directly, live and on a selected range. |
| `selectElement(idOrNull)` | Select an element as the prompt-bar **target** (prompt effects then fire on it; motion recording records for it). `null` returns the target to the word. |
| `getTarget()` | `'word'` or the targeted element's id. |
| `setPreviewBig(on?)` | Toggle **big preview**: side panels, header and timeline lanes hide and the stage frame grows to fill the window. No argument toggles. Returns the new state. |
| `setTheme(name)` | The **piece's** colour theme: `midnight` \| `bone` \| `forest` \| `cobalt`. Applies to the stage frame and the export/render only — MOTIQ's own UI always keeps its fixed dark tool theme. |
| `setType(name)` | The **piece's** type style for the word: `grotesk` \| `serif` \| `mono`. Stage-scoped, like the theme. |
| `run(command)` | Run a natural-language prompt command, exactly like typing it. Commands **chain**: `"bounce then change the word to ASHFAN"`, `"change the word motion to Ashfan after the bounce"`. With a timeline range selected, a chain is laid out as clips across the range instead of playing live. Prompts also control **elements**: `"bounce the circle"`, `"move it up"`, `"add text SALE"`, `"bring it to front"` — and any plain effect goes to the currently targeted element (see `selectElement`). |

### Effects
| Call | Effect |
|---|---|
| `applyEffect(name, opts?)` | Fire effect `name` now. With `opts.range = {a, b}` it instead adds an **FX clip** on that range; with `opts.target = elementId` the effect fires on that element (or clips onto it, with `range`). Names: `bounce, melt, explode, spin, wave, shake, drop, rise, flip, swing, fly, zoom, stretch, blur, glitch, typewriter, scramble` (clippable) plus state effects `italics, upright, big, small, slow, fast, neon, plain, rainbow, color, reset`. |
| `addEffectClip(name, range, target?)` | Add an FX clip `{a, b, name}` without firing it. During playback the effect fires when the playhead enters the clip, while the word follows any motion clip underneath (effects compose over motion). With `target = elementId` the clip's effect fires on that element instead of the word. |
| `runElementEffect(name, id)` | Fire effect `name` on the element `id` now (same effect names as the word, animated on the element's inner wrapper; `big`/`small` resize it persistently). |

> UI rule: when a range is **selected** in the timeline, prompt/panel effects
> are added as FX clips on that range instead of firing live. With no range
> selected they fire immediately (live mode).

### Timeline
| Call | Effect |
|---|---|
| `setDuration(sec)` | Timeline length, clamped 5–30 (default 10). **Decimals are honoured end to end** — 5.5 stays 5.5 in the state, the duration input (0.1 step), clip `a`/`b` times, and the renderer's frame count (`round(duration × fps)`, so 5.5s at 120fps is exactly 660 frames). |
| `selectRange(a, b)` | Select a range (order-insensitive; <0.05s clears). |
| `clearRange()` | Clear the selection. |
| `play()` / `pause()` / `stop()` | Playback transport. `stop()` also rewinds to 0. |
| `seek(sec)` | Move the playhead; background, motion offset and element visibility are applied for that time. |
| `getTime()` | Current playhead time. |
| `isPlaying()` | Boolean. |
| `removeClip(track, index)` | Remove a clip by track + index. Tracks: `"bg"`, `"motion"` (alias `"mo"`), `"fx"`, `"elements"` (alias `"el"`). Indexes follow the order in `getState()`. |

### Backgrounds
`setBackground(spec, range?)` — sets the stage background for `range`
(default: the selected range, or the whole timeline). Overlapping background
segments are replaced.

```js
setBackground({ kind: 'theme' })                       // theme colour
setBackground({ kind: 'color', value: '#b3351f' }, { a: 2, b: 4 })
setBackground({ kind: 'glass' }, { a: 2, b: 4 })       // frosted glass over animated gradient
setBackground({ kind: 'image', value: dataURL }, { a: 0, b: 5 })
```

### Elements
```js
const id = addElement({
  kind: 'image' | 'text' | 'shape' | 'icon' | 'device' | 'path' | 'seqimg' | 'cardwall',
  src,                 // image: URL or data URL
  text,                // text label
  shape: 'circle' | 'rect' | 'pill' | 'soft',
  color,               // shape fill ('soft' = radial glow disc in this colour)
  x: 0.7, y: 0.35,     // centre position, 0–1
  scale: 1,            // size multiplier
  depth: 'back' | 'mid' | 'front',
  a: 2, b: 6,          // visible range (default: selection, else playhead → +3s)
  // polish fields (all optional, all patchable via updateElement):
  fadeIn: 0.45, fadeOut: 0.45,   // seconds of smooth opacity ramp at the edges
  grad: ['#b6ff9e', '#2e9e4f'],  // vertical gradient fill (text or shape)
  glow: '#2e9e4f',               // soft glow (text-shadow / box-shadow)
  weight: 800, italic: true,     // text elements only
  font: 'Poppins',               // text elements only: render in this family
                                 // (registered via the project `fonts`, below);
                                 // absent = the piece's global type style
  w: 3.2,                        // width multiplier for rect / pill shapes
  radius: 24,                    // corner radius in stage px (rect / pill;
                                 // the inspector's Corners slider edits it)
  fill: { angle: 35, stops: [{ c: '#3b1d5e', at: 0 }, { c: '#ffb020', at: 1 }] },
                                 // full linear-gradient spec (shapes AND
                                 // text, via background-clip); wins over
                                 // `grad` when both are present
  shadow: { x: 0, y: 14, blur: 24, color: 'rgba(0,0,0,0.45)' },
                                 // drop shadow — box-shadow on shapes,
                                 // drop-shadow filter on text / images
  blur: 4,                       // element blur, px (filter)
  wrap: 430, align: 'left', leading: 1.35,
                                 // text blocks: wrap width in stage px,
                                 // line alignment, line-height multiplier;
                                 // '\n' in text always breaks lines
  keys: [ { t: 0, x: -0.25, y: 0.3 },
          { t: 1.5, x: 0.3, y: 0.3, ease: 'easeOutBack' } ],
                                 // absolute position keyframes (see below)
  glyph: '✦', ink: '#fff7ea',    // icon tiles: centred glyph + its colour
  count: { from: 0, to: 1250, prefix: '+', suffix: ' PTS' }
                       // text element counts with easeOutExpo across [a, b];
                       // thousands separators on unless commas: false
  restyle: { to: 'snow.jpg', at: 1.8, dur: 1.4 },
                       // image elements (Wave A): crossfade to `to`
                       // at `at` over `dur` with a 1.04 -> 1 settle
  images: ['a.jpg', 'b.jpg'], cols: 4
                       // cardwall elements (Wave A): the wall's
                       // image paths + grid columns; animate it with
                       // a `spread` value on the element's `keys`
});
updateElement(id, { x, y, scale, depth, a, b, text, color, src, shape,
                    fadeIn, fadeOut, grad, glow, weight, italic, font, w, count, opacity,
                    radius, fill, shadow, blur, wrap, align, leading, keys, glyph, ink,
                    masks, mask, blend, backdropBlur, glassTint,
                    d, d2, stroke, strokeW, fillPath, onPath,
                    wiggle, loop, follow, react, restyle, images, cols, layout });
                    // fill / shadow / wrap / align / leading / keys /
                    // masks / blend / d2 / onPath / wiggle / loop /
                    // follow / react accept null to clear
removeElement(id);
```
Elements are draggable inside the stage and render on the depth plane given
by `depth`: `back` (behind the word), `mid` (with the word plane), `front`
(in front). During playback, layers parallax by depth (front moves most,
back least, background least) relative to the word's motion.

#### Corners, gradients, shadows, blur
- `radius` (stage px) rounds rect/pill corners per element; absent = the
  old defaults (rect 12px, pill fully round, circle 50%). The element
  inspector has a **Corners** slider.
- `fill: { angle, stops: [{ c, at }] }` is a full CSS linear-gradient —
  `angle` in degrees (0 = to top, clockwise), `at` a 0–1 stop position,
  stop colours any CSS colour (hex or `rgba()`). It applies to shapes
  (background) and text (background-clip gradient text). The legacy
  `grad: [c1, c2]` (vertical, 2-stop) still works and is used only when
  no `fill` spec is present.
- `shadow: { x, y, blur, color }` (stage px offsets/blur) renders as
  `box-shadow` on shapes and UI-kit tiles, and as a `drop-shadow()`
  filter on text and images (so it follows the glyph/alpha outline).
- `blur` (px) applies a `filter: blur()` to the element itself.

#### Text blocks: wrap, align, leading
A text element is a single line by default. Give it `wrap` (a width in
stage px) and it becomes a block: text wraps at that width, explicit
`\n` characters break lines, `align` (`left` | `center` | `right`,
default `center`) rules the lines inside the block, and `leading`
(line-height multiplier, default 1.15) sets the line spacing. Without
`wrap`, a `\n` still breaks lines (the block hugs its longest line).

#### Position keyframes (`keys`)
`keys: [{ t, x, y, ease? }]` places the element's **centre at absolute
stage fractions** at time `t` — the way to author true entrances,
exits and moves that *stay*: before the first key and after the last
key the position holds; between keys it interpolates, warped by the
**destination** key's `ease` (a preset name; absent = smooth). `x`/`y`
may leave the 0–1 range (e.g. `x: -0.25` parks the element off-stage
left). Keyframes compose with the rest of the system: the element's
motion paths still apply on top as ambient drift (transform), depth
planes and camera parallax are untouched, and ring membership wins
over keys (a ringed element rides its ring). **The polish pass never
touches `keys`** — keyframed positions are authoritative finished
motion and pass through the renderer unchanged.
`__motiq.keysAt(id, t)` returns the interpolated centre at a time.

#### Inline media tokens, card wall, restyle (Wave A)

**Inline media tokens** — in a text element, a token written
`[img:relative/path.png]` inside `text` renders as an inline image
flowing with the words (the path resolves like an image `src`,
relative to the playground folder):

```js
addElement({ kind: 'text', scale: 1.6,
             text: 'Turn [img:assets/dog.png] ideas into films' });
```

The image renders 1em tall at the element's font size,
baseline-aligned, with a small corner radius. Every reveal lane
treats the token as **one indivisible unit**: the word presets
(`lyrichl`, `strike`, `glowsweep`, `slidein-r`, `glowbounce`)
count it as exactly one word — it takes the highlight caption box
or the strike rule as a whole — and the `typewriter` / `scramble`
element effects reveal it whole, never letter by letter. Emoji are
plain text and untouched. Limits: tokens do not apply to `onPath`
text or count-up elements, and the letter presets (`pixelate`,
`advtype`) treat a token as a blank letter unit.

**Card wall** — `kind: 'cardwall'` lays its `images` out as a
grid wall under **one shared CSS perspective**, and animates
between a fanned pile and the flat grid through a **`spread`**
value carried on the element's ordinary `keys`:

```js
addElement({ kind: 'cardwall',
             images: ['a.jpg', 'b.jpg', 'c.jpg', 'd.jpg',
                      'e.jpg', 'f.jpg', 'g.jpg', 'h.jpg'],
             cols: 4, scale: 1.6,
             keys: [ { t: 0, x: 0.5, y: 0.55, spread: 0 },
                     { t: 3.4, x: 0.5, y: 0.55, spread: 1,
                       ease: 'easeOutExpo' } ] });
```

Cards are `150 × scale` px wide (0.68 aspect, `object-fit:
cover`), gap `10 × scale` px. `spread` (0 = fanned, 1 = grid)
interpolates across the keys that carry it with the usual
destination-ease convention and holds at both ends; an element
with no spread keys sits at the settled grid. At spread 0 every
card is pulled toward the wall's centre with a per-index fan
(rotateY ±38°, rotateZ ±13°, centre scatter) computed from a
seeded hash of the card index — no randomness anywhere, so the
deterministic renderer reproduces the wall frame-exactly. Each
card's local progress lags the shared spread by a stagger derived
from its index (up to 0.3 for the last card), so the wall settles
in order. `vel` segments and `loop` do not apply to the spread
track. Patchable via `updateElement` (`images`, `cols`, `keys`).

**Cascade layout (DCTDX)** — a cardwall may carry
`layout: 'row'`: instead of a grid, the cards stand in a
**perspective cascade** — a line receding along a rising diagonal
under the same shared perspective. Card 0 is nearest (full size,
lower-left); each next card steps right and up with a shrinking
stride, its settled scale falling by ×0.86 per step, its opacity
by 0.04 (floor 0.55), all cards holding a ≈ −32° rotateY so the
row reads as one vanishing-point shot (the SaaS product-row
shot). The `spread` track works unchanged — 0 is the same fanned
pile, 1 the settled cascade — and the project camera can track
along the row. Patchable via `updateElement` (`layout`).

**Saturation track (DCTDX)** — any element's `keys` may carry a
`sat` value (1 = full colour, 0 = greyscale), interpolated with
the same destination-ease convention as `spread` and composed as
a `saturate()` term onto the element's inner filter each frame —
the desaturation storytelling beat (a scene drains to grey, then
colour returns). Elements without `sat` keys are untouched.

**Touch lift (cardwall)** — a cardwall may carry
`touch: { cursor, r, h, s }`, naming a **cursor element** whose
point lifts the cards it passes over — the hover/proximity beat
from the SaaS cascade films, where the touched tile alone rises
while its neighbours stay seated:

```js
addElement({ kind: 'cardwall', layout: 'row', images: [...],
             touch: { cursor: 'cursor1', r: 0.095, h: 56, s: 0.14 },
             keys: [ ... ] });
```

Per frame, the cursor's centre is resolved from its own `keys`
(the same `keysAt` evaluation that positions the cursor itself),
and each card's lift is a smoothstep falloff of the cursor's
distance to the card's **settled centre** (its layout position —
the fan displacement does not move the target), the distance
measured in stage-fraction units against `r` (1 at the centre,
0 at `r`). The lift composes on top of the fan transform: the
card rises by up to `h` stage px, scales by up to `1 + s`, its
shadow deepens, and it paints above its neighbours while lifted.
It is a pure function of the playhead time — no wall-clock state
— so the deterministic renderer reproduces it frame-exactly, and
it works in either layout (grid or cascade). The cursor must be
visible (inside its own window) for any lift to apply. Without a
`touch` prop the wall behaves exactly as before. Patchable via
`updateElement` (`touch`).

Motion note: the lift inherits the cursor's velocity profile
exactly — a fast constant-speed approach compresses the whole
lift into the last few frames before arrival (measured: peak
18px/frame, card frozen for most of the approach). For a clean
single-smoothstep lift, author the approach in two parts: cruise
to a gate point ~1.8·`r` from the card, then a `linear`-ease
final segment at constant speed so the distance inside `r`
shrinks linearly (~0.45 stage-frac/s gives a ~0.21s rise).

**Glass cards (cardwall)** — a cardwall may carry `glass` to make
each card a frosted-glass panel: `glass: true` for the house
treatment, or `glass: { blur, alpha, pad }` to tune it (`blur` =
backdrop frost in px, default 16; `alpha` = the body gradient's
mid white opacity, default 0.26; `pad` = the product image's
inset as a fraction of card width, default 0.06):

```js
addElement({ kind: 'cardwall', layout: 'row', images: [...],
             glass: { blur: 16, alpha: 0.26, pad: 0.06 },
             keys: [ ... ] });
```

The card body becomes translucent white over a real
`backdrop-filter` blur, with a bright 1px edge, an inset top
highlight and a diagonal gloss sheen; the product image sits ON
the plate (inset by `pad`, itself unblurred, with its own soft
shadow). It is static styling set at build time — no per-frame
cost beyond the compositor's backdrop pass — and it composes
with the fan, the `sat` track and touch lift (the lift's inline
shadow replaces the resting glass shadow while a card is up).
Without a `glass` prop the wall renders exactly as before.
Patchable via `updateElement` (`glass`).

**Steady camera (project flag)** — a project may carry
`steady: true` at the top level. The engine's playing-state
handheld parallax drift (a slow sin/cos sway of the depth
planes, ±7/±5 stage px) is live-playback flavour, but the
deterministic renderer plays while it steps, so the drift is
otherwise baked into renders and seated elements wander
(measured ~19px peak-to-peak on a cardwall). With `steady: true`
the drift is skipped and planes hold still; motion paths still
parallax normally. Projects without the flag render
bit-identically to before.

**House cursor rule for cascade / touch-lift films (user,
2026-11-17):** when rendering videos of this kind, the cursor
sweeps FAST and CONTINUOUSLY across the cards — it never stops,
dwells or brakes on a card. Cards lift as the cursor passes over
them and settle behind it. This supersedes the proof3/proof4
dip-and-hold choreography for future renders (proofs themselves
are not redone).

**Restyle** — an image element may carry
`restyle: { to, at, dur }`: at time `at` the image crossfades to
`to` over `dur` seconds (smoothstep) while the incoming image
settles from scale 1.04 to 1.0 — the "same subject, new scene"
beat. It is a second stacked `<img>` evaluated purely from the
playhead time, so renders are deterministic; the `to` image is
preloaded at build time.

```js
addElement({ kind: 'image', src: 'beach.jpg', scale: 3.2,
             restyle: { to: 'snow.jpg', at: 1.8, dur: 1.4 } });
updateElement(id, { restyle: null });   // clear
```

Use same-aspect image pairs: the overlay matches the base image's
width and keeps its own aspect height, so mismatched aspects
misalign during the fade. `at` clamps to the project duration,
`dur` to 0.05–5s.

**Particle field (Glass wave)** — `kind: 'particles'` renders a
seeded field of bubbles / sparkles / droplets inside a square box
of `300 · scale · area` px centred on the element:

```js
addElement({ kind: 'particles', scale: 2.9, depth: 'back',
  particles: { count: 44, shape: 'ring', color: '#b9dcf2', size: 30,
               sizeMin: 0.3, speed: 0.014, drift: 0.5, opacity: 0.5,
               twinkle: 0.25, blur: 4, seed: 11 } });
```

Every particle's constants (position, depth, size, phase) hash
from `(seed, index)` — no `Math.random` — and its per-frame state
is a pure function of the playhead time, so renders are
deterministic. Particles rise at `speed` box-heights/second
(nearer particles rise faster), wrap around the box with an
edge fade so the wrap never pops, sway sideways by `drift`, and
twinkle by `twinkle`. Depth (0 far → 1 near) drives size,
opacity, speed and a static DOF blur of up to `blur` px on the
farthest particles. `shape` is `'circle'` (highlight bubble),
`'ring'` (bubble outline), `'star'` (4-point sparkle) or `'dot'`.
`size` is the max particle size in px at scale 1; `sizeMin` is
the small end of the size range as a fraction of it. Counts
clamp to 400 — three layered fields (back rings, mid circles,
front stars) give the reference films' always-on atmosphere.
Patchable via `updateElement` (`particles`).

**Light trails (Glass wave)** — `kind: 'trail'` is an SVG path
(the same `d` / `vb` / `stroke` / `strokeW` props as `path`;
`d2` morphs it) drawn as three stacked strokes — halo, mid,
core — whose dash windows all end at a travelling head point,
with a white head dot riding the same point. Brightness
concentrates at the head and falls off along the tail: the
long-exposure light-ribbon look. The SVG is screen-blended, so
trails add against dark scenes.

```js
addElement({ kind: 'trail', d: 'M120,120 m-84,0 a84,84 0 1,1 168,0 a84,84 0 1,1 -168,0',
             vb: [240, 240], stroke: '#ff9a3c', strokeW: 3.4, scale: 1.9,
             trail: { len: 0.38, loop: true } });
```

`trail.len` is the visible window as a fraction of the path
length (the halo runs the full `len`, mid 0.72×, core 0.45×).
With `loop: true` the head travels the path repeatedly across
the element's `[a, b]` window — a closed circle path becomes an
orbiting light ring; without it the head travels once and the
trail is gone at the ends. Default `d` is that circle. Patchable
via `updateElement` (`trail`, plus the shared `d` / `d2` /
`stroke` / `strokeW`).

**Morph transition (Glass wave)** — an image element may carry
`morphTo: { to, at, dur, amt }`: at `at`, the image does not
crossfade (that is restyle) — it warps. The outgoing image
scales up (+0.14·`amt`), twists (+6°·`amt`) and blurs while its
saturation and brightness peak mid-swap; the incoming image
resolves from the mirrored treatment, and the two crossfade
through the warp's peak (crossfade centred at 50% of `dur`).
At film speed it reads as one form becoming another.

```js
addElement({ kind: 'image', src: 'glass/ring.png', scale: 2.05,
             morphTo: { to: 'glass/mark-m.png', at: 5.7, dur: 1.15, amt: 1.1 } });
updateElement(id, { morphTo: null });   // clear
```

Like restyle it is a second stacked `<img>`, preloaded, pure in
the playhead time. Use same-aspect pairs, and do not combine
`morphTo` with `restyle` on one element. Honest scope: this is
a warp crossfade, not a geometry morph — true form-change
(refraction, fluid) stays plate territory (`seqimg`).

#### Custom curves + velocity keys (Motion wave)
A key's `ease` may be a **cubic-bezier array** `[x1, y1, x2, y2]`
instead of a preset name (x clamped 0–1; y may leave 0–1, so
`[0.34, 1.8, 0.64, 1]` overshoots and settles onto the key). The
array form is accepted everywhere the destination-ease convention
runs: element `keys`, device `orbit` keys, `camera` keys, tilt/rot
clips and mask windows. (Motion-path clips keep named presets only —
the polish pass owns their timing.)

```js
addElement({ kind: 'shape', shape: 'circle',
  keys: [ { t: 0, x: 0.14, y: 0.6 },
          { t: 2.5, x: 0.5, y: 0.6, ease: [0.16, 1, 0.3, 1] },
          { t: 5, x: 0.86, y: 0.6, vel: true } ] });
```

A destination key may instead carry **`vel: true`**: its segment
interpolates through the neighbouring keys with the same
Catmull-Rom the polish pass applies to recorded paths
(time-parametrised, endpoints duplicated), so velocity stays
direction-continuous and **non-zero at the joint** instead of
easing to a stop — the fix for chained-segment stutter. `vel` wins
over `ease` on the same key. Measured on a straight 3-key move
(90 fps steps around the middle key): preset-eased segments crawl
at **0.016 px/frame** into the joint; `vel` keys hold
**≈2.3 px/frame** straight through it. Caveats: Catmull-Rom can
overshoot the straight line between keys on curved routes (it is a
spline through the keys, exactly like the polish pass's), and a key
bracketed by two identical neighbours still stops (its tangent is
genuinely zero).

#### 3D device (Ugoki wave)
`kind: 'device'` is a true-3D phone rendered by Three.js inside the
stage: a PBR metal body (procedural softbox environment via PMREM,
clearcoat, modelled camera module, lenses and side buttons) whose
screen is textured with **live coded UI** — a profile screen drawn
from the element's `screen` spec onto a canvas texture, so it stays
razor sharp at any angle or zoom. Everything is a pure function of
the playhead time, so the deterministic file renderer reproduces it
frame-exactly. If Three.js/WebGL is unavailable the element degrades
to the same coded UI on a flat 2D canvas.

```js
addElement({ kind: 'device', scale: 1.1, body: '#c9ced6',
  screen: { title: 'Ava Stone', sub: '@ava.creates', accent: '#ff5a3c',
            cta: 'Follow', live: true,
            stats: [['128','Posts'], ['84K','Followers'], ['312','Following']] },
  orbit: [ { t: 0, az: -30, pol: 84, dist: 5.4 },
           { t: 2, az: 18, pol: 74, dist: 4.0, ease: 'easeOutExpo' },
           { t: 3.5, az: 150, pol: 80, dist: 4.4 } ] });
addOrbitKey(id, { t: 5, az: 205, pol: 88, dist: 4.8 });
orbitAt(id, t);   // interpolated { az, pol, dist } (degrees / scene units)
updateElement(id, { screen: {...}, body: '#3a3d42', orbit: [...], az, pol, dist });
```
- `body` — body colour (any CSS colour; default titanium `#c9ced6`).
- `screen` — the coded-UI spec: `title`, `sub`, `accent`, `cta`,
  `stats` (up to 3 `[value, label]` pairs) and `live` (animates the
  LIVE card's equalizer bars from the playhead clock, 24 buckets/s).
  Patching `screen` redraws the texture; patching `body` rebuilds
  the phone.
- `orbit` — camera keys `{ t, az, pol, dist, ease? }`: azimuth and
  polar angle in degrees, distance in scene units (phone height
  ≈ 3.1; useful range 2.4–9). Interpolation follows the camera-key
  convention — destination key's easing, smoothstep when absent,
  holds before the first and after the last key. `az` / `pol` /
  `dist` set the static pose when no keys exist. Element `keys`,
  motion paths, pose (rx/ry/rot) and depth planes compose as usual:
  they move the canvas; the orbit moves the camera inside it.

#### Masks & reveals (Polish wave)
An element may carry `masks`: timed clip-path reveals. Each mask is
`{ shape, a, b, from, to, ease?, dir, cx, cy }`:

```js
addMask(elId, { shape: 'circle', a: 0.5, b: 2.5, ease: 'easeOutExpo' });
updateElement(id, { masks: [ { shape: 'wipe', a: 1, b: 3 } ] });
updateElement(id, { mask: { shape: 'rect', dir: 'up', a: 2, b: 4 } }); // single-mask shorthand
__motiq.maskCssAt(elId, t);   // the element's clip-path string at t
```

- `shape`: `'circle'` (radius grows from `(cx, cy)`, fractions of the
  element box), `'rect'` (an `inset()` edge retreats in direction
  `dir`: `left` | `right` | `up` | `down` | `center`), `'wipe'` (a
  slanted edge sweeps left → right).
- Progress runs `from` → `to` (0–1, defaults 0 → 1) across the mask's
  own `[a, b]` window, warped by `ease` (a preset name) or a smoothstep
  when absent. Before the window the element sits at `from`; after it,
  it holds at `to` — so a mask is also how an element hides again
  (`from: 1, to: 0`).
- With several masks, the **last one whose window has started**
  governs. Masks are element fields with their own timing windows —
  the FX-clip-style timed reveal lives here (compare `tilts`/`rots`).
- Prompt bar: *"circle reveal the panel"*, *"wipe reveal the title"*,
  *"reveal the circle"* (rect by default). The element panel's Reveal
  row adds a mask over the element's range (or the selected range).
- **Element-as-matte is not modelled:** neither the DOM runtime nor
  the frame-stepped screenshot renderer can composite one live
  element's alpha over another, so there is no matte field — masks
  cover reveal/hide animation; a matte would need a separate canvas
  compositing path.

#### SVG path elements: draw-on + morph (Polish wave)
`kind: 'path'` is an SVG path that **draws itself in** across its
`[a, b]`: stroke-dashoffset follows the eased progress (`ease` field
honoured, same presets as elsewhere).

```js
addElement({ kind: 'path', d: 'M10,140 C60,20 120,150 180,40',
             d2: 'M10,40 C60,140 120,30 180,140',     // optional morph target
             stroke: '#8be04e', strokeW: 7, vb: [240, 160], scale: 1.25 });
```
- `d` — path data in the `vb` viewBox (default `240×160`); the SVG
  renders `300 × scale` stage px wide. `stroke` (default: the element
  `color`), `strokeW` (viewBox units), `fillPath` (default `'none'`).
- `d2` — morph target: the path data lerps `d → d2` over the same
  span with the same eased progress. The morph only applies when both
  paths share the **exact command sequence and number counts**;
  otherwise `d` holds (never a garbled intermediate).
- Prompt bar: *"add a path"*, *"draw a line"*.

#### Text on a path (Polish wave)
A text element may carry `onPath`, laying its characters out one by
one along a curve or a straight line (canvas-measured in the
element's own font, so page and renderer agree exactly):

```js
updateElement(id, { onPath: { shape: 'arc', sweep: 160 } });  // degrees of arc
updateElement(id, { onPath: { shape: 'arc', r: 170 } });      // or radius, stage px
updateElement(id, { onPath: { shape: 'line', angle: -14 } }); // straight, tilted
updateElement(id, { onPath: null });
```
Characters are placed at build time (static layout; the element's
motion, pose and FX still animate the whole). Count-ups and the
letter/word presets do not apply to on-path text. Prompt bar: *"put
the text on a circle"*, *"angled text"*.

#### Blend modes + true glass (Polish wave)
```js
updateElement(id, { blend: 'multiply' });       // or screen, overlay,
                                                // soft-light, difference,
                                                // plus-lighter (add); null = normal
updateElement(id, { backdropBlur: 16 });        // true glass, px
updateElement(id, { backdropBlur: 16, glassTint: 'rgba(160,200,255,0.22)' });
```
- `blend` sets `mix-blend-mode` on the element. Blending composites
  **within the element's depth plane** — the planes are stacking
  contexts by design (parallax + 3D perspective), so a front-plane
  element blends with front-plane content beneath it, not with the
  background layers.
- `backdropBlur` is **true glass**: a `backdrop-filter` blur over
  whatever is painted behind the element, on shape / icon / window
  elements. Without an explicit `fill`/gradient, a shape's fill
  becomes its `color` at 35% alpha so the blur reads (or set
  `glassTint` yourself). The deterministic renderer runs the same
  Chromium compositor, so rendered frames carry the identical blur —
  verified in the polish-wave proof (sharp text behind a glass panel
  measures blurred inside the panel, sharp outside it).
- Prompt bar: *"blend the circle multiply"*, *"make the panel glass"*.
  The element panel has Blend and Glass blur controls.

#### Post finish: grade, bloom, grain (Polish wave)
A project-level post chain, stored as `proj.post` and applied by the
**renderer's encode step** (never baked into captured frames):

```js
__motiq.setPost({ grade: { exposure: 0.25, contrast: 1.15, saturation: 1.25, warmth: 0.5 },
                  bloom: { threshold: 0.55, strength: 0.9 },
                  grain: 22 });
__motiq.setPost({ grain: 0, bloom: null });   // patch off again
```
- `grade`: `exposure` (EV, −2…2), `contrast` (0.4…2), `saturation`
  (0…3), `warmth` (−1…1, midtone red/blue balance). Rendered with
  ffmpeg `exposure` + `eq` + `colorbalance`.
- `bloom`: highlights above `threshold` (0…1) are blurred and
  screen-blended back at `strength` (0…1.5) — a split / threshold /
  gaussian / blend graph in the encode.
- `grain`: film grain amount 0…64 (ffmpeg temporal `noise`). The
  filter is a pure function of frame position — verified
  byte-identical across repeated encodes — so renders stay
  reproducible: same motion file + same post → same MP4.
- The page previews the **grade only** (a CSS approximation on the
  stage frame); bloom and grain exist only in the render. The preview
  is disabled inside the render context, so frames are graded exactly
  once. A render result reports the effective chain under `post`
  (`null` = no post; the encode is then byte-identical to the
  pre-polish lane). The polish pass passes `post` through unmodified.

#### Icon tiles
`kind: 'icon'` is a frosted tile: a rounded rect (90 × `scale` px,
`radius` applies, default 24% of size) with a translucent fill
(`color` at low alpha, or the `fill` gradient spec, or plain frosted
white), a subtle border and a centred glyph — `glyph` (a character,
default `✦`) in `ink` colour, or a small image when `src` is set.
Also creatable from the ＋ Element popover ("✦ Icon tile").

#### Pose: 3D tilt + in-plane rotation (all elements)
```js
addElement({ kind: 'text', text: 'TILT', rx: 12, ry: -8, rot: -6 });
addTiltClip(id, { a: 0, b: 1.4, rx0: 18, ry0: -12, rx1: 0, ry1: 0, ease: 'easeOutBack' });
addRotClip(id,  { a: 2, b: 3, from: -30, to: 0, ease: 'spring' });
updateElement(id, { rx, ry, rot, tilts: [...], rots: [...] });
```
`rx`/`ry` are static rotateX/rotateY degrees (stage planes carry a CSS
perspective); `rot` is a static 2D in-plane rotation. `tilts` / `rots`
clips animate them across `[a, b]` with an easing preset (see *Easing
presets*). All default to 0 / absent — flat rendering is unchanged.
Pose is evaluated purely from the playhead time, so the deterministic
renderer honours it frame-exactly. The element panel also has Tilt X /
Tilt Y / Rotate sliders for the selected element.

#### Procedural secondary motion (Motion wave)
Per-element modifiers that ride on top of authored motion without
baking. All three are pure functions of the playhead time (seeded,
no `Math.random`), compose with masks / blend / glass / post, and
pass through the polish pass untouched. Set via `addElement` /
`updateElement` (the field name with `null` clears it).

```js
updateElement(id, { wiggle: { amp: 0.03, freq: 0.9, rot: 7, seed: 3 } });
updateElement(id, { loop: { n: 3, mode: 'pingpong' } });
updateElement(id, { follow: { leader: 'el1', lag: 0.4 } });
__motiq.wiggleAt(id, t);   // the element's wiggle offset at t (or null)
```

- **`wiggle: { amp, freq, rot, seed }`** — a smooth seeded
  oscillation on position and rotation: `amp` is the position
  amplitude in stage fractions (0–0.25), `freq` in Hz (0.05–8),
  `rot` the rotation amplitude in degrees (0–45), `seed` any number
  (different seeds = unrelated wiggles). Two detuned sines per axis,
  phases derived from the seed. An edge envelope fades the wiggle in
  and out at the element's own `[a, b]` edges so it never pops.
- **`loop: { n, mode }`** — replays the element's authored motion
  inside its own window: the `keys` span (first→last key) and/or
  each motion path's `[a, b]` window is replayed `n` times
  (2–20). `mode: 'repeat'` restarts from the top each cycle (a
  visible jump back unless the motion itself loops); `'pingpong'`
  alternates direction, so it joins seamlessly. The window itself
  does not move — the motion is time-compressed into it.
- **`follow: { leader, lag }`** — follow-the-leader stagger: the
  element copies the **leader element's** authored motion (keys,
  motion path, pose) evaluated at `t − lag` (lag 0–10s). One hop
  only — a leader's own `follow` is not chased — and a missing or
  self leader is ignored. The follower keeps its own visibility
  window, depth, scale, kind and wiggle; the leader's `loop` rides
  along (it lives inside the leader's evaluation). Ring membership
  still wins over keys on the follower, as before.
- Prompt bar: *"wiggle the circle"*, *"stop wiggle the circle"*,
  *"loop the circle 3 times"*, *"ping pong the circle"*,
  *"remove loop the circle"* (defaults: wiggle amp 0.02 / freq 0.8 /
  rot 4°, loop n 3 repeat). `follow` is API-only — it needs a second
  element reference the prompt grammar doesn't carry.

#### Audio: project track + reactive elements (Audio wave)
A project may carry ONE audio track, set via the API (or the
`motiq_set_audio` MCP tool):

```js
__motiq.setAudio({ src: 'audio/track.wav', name: 'Track', offset: 0,
                   rate: 50, peaks: [0, 0.12, 1], beats: [0.502, 1.502] });
__motiq.setAudio(null);            // clear the track
__motiq.getAudio();                // the stored spec (or null)
__motiq.audioEnvAt(t);             // envelope value at timeline time t
__motiq.audioBeatAt(t);            // beat pulse at timeline time t
__motiq.reactAt(id, t);            // an element's react evaluation at t
```

- `src` — the audio file, in the fonts-style asset pattern: a path
  relative to the playground folder (`audio/…`) or absolute. The
  page plays it for **preview only**, in sync with the transport —
  play/pause/seek follow the playhead, honouring `offset`. The
  deterministic renderer never plays it; it muxes the file into
  the MP4 in the encode step (see *Rendering* below).
- `offset` — seconds the audio is shifted against the timeline
  (positive = the audio starts later; clamped ±30).
- `rate` / `peaks` / `beats` — the stored analysis, computed once
  outside the page by `motiq_analyze_audio` (ffmpeg decode, stdlib
  onset detection): `peaks` is the max-abs envelope at `rate`
  buckets/second (5–100, default 50), normalised 0–1; `beats` are
  onset times in **audio** time. The Studio timeline shows an
  **AU lane** — waveform + beat markers drawn from these arrays;
  the page never decodes audio to draw or to evaluate.

An element may carry `react: { prop, gain, smooth?, source }`
(set via `addElement` / `updateElement`; `null` clears):

```js
updateElement(id, { react: { prop: 'scale', gain: 0.9, source: 'env' } });
```

- `prop`: `scale` — transform multiplier `1 + gain·v`; `opacity` —
  multiplier `(1 − gain) + gain·v` over the element's faded
  opacity; `y` — vertical offset `−gain·v` of stage height
  (positive gain lifts on the beat); `glow` — a `drop-shadow` of
  `gain·v` px in the element's glow/colour, composed after the
  click pulse on the inner filter.
- `source`: `env` (the stored envelope at the playhead) or `beat`
  (1 on each beat, exp decay τ ≈ 0.12 s). `smooth` (0–1 s)
  causally averages the envelope over that window.
- `gain` defaults / clamps per prop: scale 0.5 (−2…2), opacity 1
  (0…1), y 0.08 (−0.5…0.5), glow 24 (0…80).

**Evaluation is a pure function of the playhead over the stored
arrays** — no WebAudio, no live decoding at render time — so the
page preview and the deterministic renderer agree exactly.
Composition order per frame: base position → `keys` / motion
path / `follow` → `wiggle` → **react (y, then scale)** in the
transform; opacity = base × fades × **react**; inner filter =
base → click pulse → **react glow**. React reads the raw playhead
(it does not follow a leader or loop with `loop`) — it is the
element's own drive, like `wiggle`. API-only, like `follow`.

#### UI kit elements
New `kind`s, creatable from the **＋ Element** popover and the API, styled
by the stage theme/type and sized by `scale` (extra fields patchable via
`updateElement`):
```js
addElement({ kind: 'window', title: 'Planboard', text: 'Line one\nLine two' });
                       // panel with title bar (three dots + title); body = text lines
addElement({ kind: 'button', text: 'Build it', presses: [6.55] });
                       // pill button; dips (scale) at each press time
addElement({ kind: 'input', label: 'New plan', text: 'Describe…', typeDur: 1.6 });
                       // field whose text types out from `a` over typeDur
                       // seconds (default: the element's whole range),
                       // with a blinking block caret
addElement({ kind: 'chat', text: 'Done!', tail: true });
                       // message bubble with avatar dot; tail: false hides the tail
addElement({ kind: 'toggle', text: 'Auto-plan', on: false,
             flips: [{ t: 2.9, on: true }] });
                       // switch; flips animate the knob at their times
addElement({ kind: 'cursor', clicks: [6.55] });
                       // scripted arrow cursor; motion-path it with
                       // recordPath like any element; at each click time it
                       // dips and emits an expanding ripple ring
```
Button presses, toggle flips, cursor clicks/ripples, input typing and the
caret are all pure functions of the playhead time — no wall-clock state —
so they render deterministically.

### Motion paths
```js
recordPath(points, range, elementId?, opts?)
// points: [{ t, x, y }] — t in seconds from the clip start, x/y normalised.
// Replaces any motion clip on the exact same range.
// With elementId, the path is stored on that element and the element
// follows it during playback (the UI's Motion button does the same when
// an element is targeted).
// opts.ease: an easing preset stored on the clip (see below).
```
The UI's **● Motion** button records the same structure live from cursor
movement over the stage for the selected range.

### Camera
A project-level camera track (`proj.camera`), edited via the **📷 Camera**
popover (keys also appear on the timeline's CAM lane and can be deleted
like any clip):
```js
addCameraKey({ t: 1.4, x: 0.5, y: 0.47, zoom: 1.3, ease: 'easeOutExpo' });
listCameraKeys();            // → [{ t, x, y, zoom, ease? }, …]
clearCamera();
zoomTo(elementIdOrPoint, { at, duration: 1.2, zoom: 1.6, ease: 'smooth' });
cameraAt(t);                 // interpolated { x, y, zoom } at a time (or null)
```
A key says "at time `t`, stage point (x, y) sits at the frame centre at
this zoom". Between keys the camera interpolates with the *destination*
key's easing. No keys = static camera; existing projects are unaffected.
The depth planes parallax against camera pans with their usual factors
(bg 0.12, back 0.45, mid 1, front 1.3), so a push-in separates the layers.
Element dragging in the editor compensates for the current camera.

### Text-animation preset pack
Five presets reproduce the reference pack's grammar: **the entering /
active unit glows in an accent colour, then settles to the text's
normal colour.** Pending units are `display:none`, so the line stays
centred as it grows. They work on the stage word (fire via
`applyEffect(name)` or an untargeted FX clip) and on text elements
(targeted FX clip or `applyEffect(name, { target, accent })`).

| name | unit | behaviour |
|---|---|---|
| `pixelate` | letter | letters type in; the current letter renders as a coarse pixel mosaic (glyph alpha sampled via canvas, 3×4 → 5×7 blocks) resolving into the crisp glyph; a gradient pixel caret rides the typing point |
| `advtype` | letter | advance typewriter: incoming glyphs arrive as wavy liquid-distorted smears (SVG `feTurbulence` + `feDisplacementMap`, five filter slots) settling into clean glyphs |
| `glowsweep` | word | words appear in sequence; each word lights up with the accent glow (+ a ✦ sparkle) then settles plain as the next word lights |
| `slidein-r` | word | words slide in from the right one at a time, entering with the glow accent, settling plain; the line recentres as it grows |
| `glowbounce` | word | words bounce in with staggered landings, the entering word carrying the glow accent, settling plain |
| `lyrichl` | word | **lyric highlight captions** (Ugoki wave): the whole line is on stage from the start, upcoming words dimmed; the active word wears a solid accent caption box while it is "sung", sung words settle to full ink. From a clip, activation distributes across the clip's span — the timing-map importer emits one clip per lyric line |
| `strike` | word | **strikethrough correction** (Ugoki wave): a red rule draws itself across the struck words, they redden and dim, then the correction tail reveals with the accent glow and settles plain — the "No ~~After Effects~~" device. On text elements the struck words are the element's `strike` field (word indexes) and the correction starts at `corrFrom` (default: last struck index + 1); with no fields, the last word is struck and there is no correction |

- **Accent parameter:** default `#ff7d1f` (the reference orange).
  `__motiq.setPresetAccent('#ff7d1f')` changes the global default; an
  FX clip may carry its own `"accent"` field (set via
  `addFxClip(name, range, target, { accent })`) which wins for that
  clip. Text-element (count-up) elements fall back to a plain fade.
- **Timing:** fired live, each preset uses its natural duration
  (pixelate ≈ 0.35 + 0.08/letter capped 2.6s, advtype similar,
  glowsweep 0.52s/word, slidein-r 0.46s/word, glowbounce 0.3s/word +
  landings, lyrichl 0.45s/word, strike ≈ 2.4s). Fired from a timeline
  clip, the internal timing stretches to the clip's length.
- Prompt parser understands: "pixelate / mosaic", "advance typewriter /
  liquid type", "glow sweep / glowing text", "glow bounce",
  "slide in", "lyric / karaoke / caption highlight" (lyrichl),
  "strike / strikethrough / correction" (strike).
- Text elements accept `strike: [wordIdx, …]` and `corrFrom: n`
  fields (patchable via `updateElement`) that steer the `strike`
  preset; see the table above.

### MotionType pack (Kreevo MotionType 2.1 grammar)

All 26 MotionType presets are first-class MOTIQ text effects. Ten map
onto effects MOTIQ already had — `rise` (Rise), `typewriter` (Typing),
`scramble` (Decode), `slidein-r` (Slide), `wave` (Wave), `bounce`
(Bounce), `shake` (Shake), `flip` (Flip), `spin` (Spin), `neon`
(Neon Glow) — and the rest are new, driven by ONE parametric engine
(`fxMotion`) on the same kit plumbing as the preset pack above, so
they work on the stage word and on text elements alike:

| name | MotionType | unit | behaviour |
|---|---|---|---|
| `blurin` | Blur In | letter | letters resolve out of a 14px blur + fade |
| `pop` | Pop | letter | letters spring from scale 0 with a back-out pop |
| `softreveal` | Soft Reveal | word | words settle in with a small rise + soft blur, expo ease |
| `wordfocus` | Word Focus | word | words sit dim + blurred; each snaps into focus in turn and stays sharp |
| `linelift` | Line Lift | word | words lift up out of a bottom clip mask |
| `keynote` | Keynote Title | line | whole line lands Apple-style: scale 1.07→1, blur off, letter-spacing .13em→0 |
| `elastic` | Elastic | letter | letters stretch in on an elastic spring |
| `float` | Float | letter | a gentle two-wave sine bob through the letters, ends at rest |
| `maskreveal` | Mask Reveal | word | each word wipes out of a clip mask |
| `wipe` | Wipe | line | the whole line wipes in via clip-path |
| `gradreveal` | Gradient Reveal | letter | letters fade in wearing an accent colour ramp, then settle to ink |
| `zoomin` | Zoom In | line | the line rushes from scale 1.45 + blur and lands sharp |
| `counter` | Counter | line | counts 0 → the number inside the text (prefix/suffix/decimals/commas preserved); plain text counts 0→100 |
| `shiny` | Shiny | letter | style add-on: a white light sweep passes over the settled text, twice |
| `gradient` | Gradient | — | style add-on: persistent accent ramp fill across the letters (cleared by `plain`/`reset`) |
| `outline` | Outline | — | style add-on: persistent hollow letters, 2px ink stroke (cleared by `plain`/`reset`) |

- **Control model (`mt` opts):** an FX clip, an `applyEffect` call or
  a prompt step may carry `mt: { unit:'letter'|'word'|'line',
  dir:'up'|'down'|'left'|'right', amt:<px travel>, stag:<s>,
  dur:<s>, blur:<px>, feel:'smooth'|'bounce',
  phase:'in'|'out'|'inout' }`. It is stored on the clip as `"mt"` and
  overrides the preset defaults for that run. Prompt phrases:
  "by word / by letter / whole line", "from left / right / above /
  below", "bounce feel", "in and out".
- **Sound-effect sync** (a MotionType AE-panel extra) is out of
  scope: MOTIQ renders silent films with separate audio lanes.

### Keynote pack: aurora, rings, progress, click pulse, bloom

**Aurora backgrounds** — a bg segment kind that renders an animated,
flowing multi-colour gradient wash. Blob positions are a pure function
of the project clock, so the file renderer reproduces them exactly.

```js
setBackground({ kind:'aurora', colors:['#ff7a5c','#e83a0c','#ffb020'],
                speed:1, dark:0.55, base:'#160503' }, { a:0, b:6 });
```
`colors` 2–4 hex colours; `speed` flow rate (0.1–4); `dark` vignette
strength (0–1). Also available from the BG panel's "Aurora gradient"
button.

**Bloom flash transitions** — any bg segment may carry `flashIn` /
`flashOut` (`{ color, dur }`, seconds): the flash layer (above the back
plane, below mid/front, so front-plane elements stay readable over a
white bloom) starts opaque and decays (flashIn) or ramps to opaque at
the segment's end (flashOut). Set via `setBackground(spec)` fields or
the BG panel's "Bloom flash in" button.

**Ring carousel** — elements ride a shared ring and rotate together
under ring clips:

```js
addRing({ id:'r1', cx:0.5, cy:0.5, r:0.30 });            // centre + x-radius (fractions)
addElement({ kind:'chat', text:'Notes', ring:'r1', ringPhase:60, a:5, b:9 });
addRingClip({ ring:'r1', a:5, b:9, from:0, to:200, ease:'smooth' });
ringAngleAt('r1', t);                                     // current angle (deg)
```
Each ringed element is placed on a flat ellipse (y-radius = 0.20 × r):
front cards scale up and read opaque, back cards shrink and fade,
sides turn edge-on (`rotateY`), z-order follows depth. The ring drives
the element's outer node — its own x/y and motion clips are overridden
while ringed; pose (rx/ry/rot) and FX still compose on the inner node.
A centre element is just a normal element at (cx, cy), not ringed.
Ring clips appear on the FX timeline lane and can be deleted there;
the element panel has Ring id + Ring phase fields.

**Progress bar element** — `addElement({ kind:'progress', from:0,
to:100, ease:'easeOutExpo' })`: a glass pill whose fill, counting %
label and flowing sheen are driven by progress across the element's
own a–b range (eased by its `ease` field when set). Also in the
＋Element menu.

**Click pulse** — cursor `clicks` entries may be objects:
`clicks: [1.2, { t: 3.6, pulse: 'el7', color: '#ffb020' }]`. At that
click, the named element pulses with a glow (drop-shadow swell +
brightness, 0.5s envelope) in addition to the cursor's own ripple.
Plain-number clicks behave as before.

### Easing presets
Motion clips (`recordPath` opts, word + element paths), FX clips
(`addEffectClip(name, range, target, { ease })`), camera keys, tilt clips
and rot clips accept an `ease`:
`'linear' | 'easeOutExpo' | 'easeOutBack' | 'spring' | 'smooth'`.
Key/clip timing fields that follow the destination-ease convention
(element `keys`, `orbit` keys, `camera` keys, tilt/rot clips, mask
windows) additionally accept a cubic-bezier array
`[x1, y1, x2, y2]` or a `vel: true` velocity-continuous segment —
see *Custom curves + velocity keys (Motion wave)* above. Motion-path
clips and FX clips keep named presets only.
At time-fraction *u* of the clip, travel has covered fraction *E(u)* of
the path; `easeOutBack`/`spring` rise above 1, so travel overshoots the
end point along the path and settles back. `'smooth'` (or no field) is
the classic behaviour. For FX clips the preset maps to the equivalent
GSAP ease and drives the effect's principal tween (single-tween effects
and the text typewriter/scramble); multi-segment effects keep their
authored internal eases. The polish pass respects a chosen easing on a
motion clip: it re-times travel by *E(u)* instead of applying its own
velocity shaping (smoothing and its deviation cap still apply), then
drops the field so playback doesn't warp twice.

### Project state
`getState()` returns the full project as JSON-safe data; `loadState(json)`
restores it (word, theme, type, duration, selection, all tracks, UI state).

```jsonc
{
  "version": 3,                  // v2 files still load; new fields default off
  "word": "MOTION",
  "theme": "midnight",           // midnight | bone | forest | cobalt
  "type": "grotesk",             // grotesk | serif | mono
  "duration": 10,                // 5–30, decimals allowed (5.5)
  "stage": "landscape",          // landscape (1280×720) | portrait (720×1280);
                                 // absent = landscape
  "selection": { "a": 2, "b": 4 } | null,
  "bg": [
    { "a": 2, "b": 4, "kind": "glass" },
    { "a": 4, "b": 6, "kind": "color", "value": "#b3351f" },
    { "a": 6, "b": 8, "kind": "image", "value": "data:image/…" },
    { "a": 8, "b": 10, "kind": "theme" }
  ],
  "motion": [
    { "a": 0, "b": 2, "points": [{ "t": 0, "x": 0.5, "y": 0.5 }, { "t": 1.2, "x": 0.3, "y": 0.35 }] }
  ],
  "camera": [ { "t": 0, "x": 0.5, "y": 0.5, "zoom": 1 },
              { "t": 2, "x": 0.4, "y": 0.45, "zoom": 1.6, "ease": "easeOutExpo" } ],
  "fx": [ { "a": 0, "b": 2, "name": "bounce" },
          { "a": 2, "b": 4, "name": "spin", "target": "el1", "ease": "spring" } ],   // target = element id (omit = the word)
  "words": [ { "a": 2, "b": 10, "text": "ASHFAN" } ],              // word becomes ASHFAN at 2s
  "elements": [
    { "id": "el1", "kind": "shape", "shape": "circle", "color": "#e0492e",
      "text": "LABEL", "src": "",
      "x": 0.7, "y": 0.35, "scale": 1, "depth": "front", "a": 2, "b": 6,
      "motions": [ { "a": 2, "b": 4, "points": [{ "t": 0, "x": 0.7, "y": 0.35 }] } ] }
  ],
  "fonts": [
    { "family": "Poppins", "src": "fonts/Poppins-Regular.ttf", "weight": 400 },
    { "family": "Poppins", "src": "fonts/Poppins-SemiBold.ttf", "weight": 600 },
    { "family": "Some Var", "src": "fonts/SomeVar[wght].ttf", "weight": "100 900" }
  ],
  "post": { "grade": { "exposure": 0.25, "contrast": 1.15, "saturation": 1.25, "warmth": 0.5 },
            "bloom": { "threshold": 0.55, "strength": 0.9 }, "grain": 22 },
                                 // project post chain (Polish wave);
                                 // absent/null = no post
  "audio": { "src": "audio/track.wav", "name": "Track", "offset": 0,
             "rate": 50, "peaks": [0, 0.12, 1], "beats": [0.502, 1.502] },
                                 // project audio track (Audio wave):
                                 // src + offset + the stored analysis
                                 // (peaks envelope / beat onsets);
                                 // absent/null = no track. Elements
                                 // may carry a `react` field (above)
  "ui": { "italic": false, "scale": 1, "speed": 1, "neon": false, "rainbow": false, "colorIdx": -1 }
}
```

#### Stage orientation
`"stage": "portrait"` makes the stage a 9:16 box (720×1280 stage px);
`"landscape"` (or an absent field — every older project) is the 16:9
box (1280×720). The stage frame, background segments, camera and depth
planes all live inside the box, so they honour the orientation
automatically; element positions stay centre fractions of whichever
box is active. The deterministic renderer captures portrait projects
at 720×1280 (scale 1.5 → exactly 1080×1920).

#### Per-element fonts
A text element may carry `font: '<family>'`. The project-level
`fonts` registry lists the faces that exist for those families:
`{family, src, weight?, style?}` — `src` is a font file under
`fonts/` (relative to the page), `weight` is a number (400) or a
variable-font range string (`"100 900"`), `style` is `"italic"` when
present. On `loadState` the page replaces a dedicated style element
with one `@font-face` per entry and immediately kicks off each face's
load, so the deterministic renderer — which awaits
`document.fonts.ready` after `loadState` — never captures a fallback
face mid-swap. An element with `font` renders in that family with its
own `weight`/`italic` on top; an element without it uses the piece's
global type style, unchanged. `getState()` round-trips both `font`
and `fonts`; projects without either load exactly as before. The
element inspector shows the family name when one is set (display
only — no picker).

Notes:
- Word clips are end-fitted automatically: each clip's `b` becomes the next clip's `a` (or the duration). Seeking/playback applies the word for the current time; before the first clip the base `word` shows.
- Image `value`/`src` may be object URLs during a session, but **data URLs**
  are recommended so state survives a reload.
- Playback is driven by a single `requestAnimationFrame` clock; the whole UI
  chrome auto-hides during playback and during screen recording, and returns
  on pointer move, Esc, or when playback ends.

### Components + scene templates (Speed wave)

Reusable building blocks, so a scene built once can be reused in
one call. The **page** owns extraction / instantiation / slicing;
the **MCP server** owns the on-disk libraries — `components/` and
`templates/` folders beside the page, in the fonts/ + audio/ asset
pattern (see `mcp/README.md` for the six library tools).

**Components** — a named group of elements with their full state:

```js
const comp = __motiq.saveComponent('nexora-cards', ['c1_bg', 'c1_title', /* … */]);
// → { kind: 'motiq-component', version: 1, name: 'nexora-cards',
//     t0: 10.3,                       // earliest start in the group
//     elements: [ …full element objects… ],
//     fx: [ …FX clips whose target is one of the elements… ],
//     rings: [ …rings the elements ride… ],
//     ringClips: [ …clips for those rings… ],
//     fonts: [ …registry entries for the elements' `font` families… ] }
const res = __motiq.instantiateComponent(comp, { at: 1.5, dx: 0, dy: 0 });
// → { ids: { c1_bg: 'el41', … }, rings: { r1: 'r1' },
//     elements: 38, fx: 5 }
```

- `saveComponent(name, ids?)`: with `ids`, exactly those elements;
  without, the elements overlapping the **selected range** — or all
  elements when nothing is selected. Returns `null` when nothing
  matches.
- `instantiateComponent(comp, opts?)`: `at` is the timeline time
  the component's `t0` lands on (default: its saved timing);
  `dx`/`dy` shift every absolute position (element x/y, keyframe
  and motion-path points, ring centres) in stage fractions. Every
  element gets a **fresh id** from the page's own sequence, and all
  internal references are remapped to the new instances: `follow`
  leaders, FX-clip targets, cursor-click `pulse` targets and ring
  membership. A reference pointing **outside** the component is
  dropped (a `follow` is removed, a pulse degrades to a plain
  click) — nothing ever points at a source-project id. Ring ids
  are kept when free in the target project, suffixed (`r1-2`)
  when taken; the ring definition is copied either way. Font
  entries the elements use are merged into the project registry
  (deduplicated by family + src). If the placed fragment runs past
  the timeline end, the project duration grows to fit (clamped
  5–30). Returns the id/ring maps, or `null` for an empty/invalid
  component.
- Prompt bar: **"insert the \<name\> component at 3s"** (the `at`
  part is optional) fetches `components/<slug>.json` from beside
  the page and instantiates it; an unknown name reports back in
  the feedback line and inserts nothing. Names slugify
  (lowercase, non-alphanumerics → `-`) — the same rule the server
  uses for the library files.

**Templates** — a whole project state, or a time-range slice of
one, that a new project is created from in one call:

```js
const state = __motiq.extractTemplate({ a: 10.3, b: 16.9 });
__motiq.applyTemplate({ name: 'feature-cards', title: 'Feature cards',
                        state }, { duration: 5 });
// → { title: 'Feature cards', duration: 5, elements: 56 }
```

- `extractTemplate(range?)`: no range = the full `getState()`.
  With a range, every timed track is sliced to it and re-based to
  0: bg / motion / fx / words / ring clips are clamped, elements
  keep their internal timing shifted by `−a` with their windows
  clamped to `[0, b−a]`, camera keys inside the range shift (an
  interpolated key is prepended at 0 so the slice opens with the
  source's camera pose), rings survive only if a kept element
  rides them, `duration` becomes `b − a`, and the **audio track
  is dropped** (a slice cannot carry it honestly — its analysis
  arrays are timed against the full piece).
- `applyTemplate(tpl, opts?)`: accepts the server's wrapper
  (`{ kind, name, title, state }`) or a bare state. Applies
  `opts.duration` (seconds) over the template's own, then
  `loadState`. `opts.title` / the wrapper's title is the
  instance's display title, returned in the result — the project
  state itself carries no title field. Note `loadState`'s
  duration clamp (5–30) still applies, so a 3.1 s template opens
  as a 5 s project whose scene holds its final frame.
- The library ships three starter templates, all extracted from
  real projects through these very calls: **feature-cards**
  (NEXORA scene 4, the three glass cards, 6.6 s), **title-card**
  (NEXORA's brand finale, sliced 3.1 s) and
  **caption-lower-third** (a timing-importer captions project,
  5.8 s) — plus the **nexora-cards** component (the 38 card
  elements, ready to drop into any project).

## Rendering (via the MCP server)

The project state JSON doubles as the **motion file**. The MCP server
(`mcp/`) renders it with `motiq_render` / `motiq_render_file`: the state
is first **polished** — motion paths (the word's track and per-element
paths alike) are resampled through a spline, velocity-shaped by path
curvature, and given an overshoot + settle, because a recorded path is
direction, not finished motion — then rendered **deterministically**
under a virtual clock at 90 or 120 fps, stage 1280×720, H.264 CRF 17.
A clip carrying an easing preset keeps it through the polish (travel is
re-timed by the preset instead of the velocity shaping). The stage size
can be overridden for a render by setting `MOTIQ_RENDER_W` /
`MOTIQ_RENDER_H` in the server's environment (e.g. 1920×1080).
**Render scale:** both render tools accept `scale` (default 1) — the
capture is re-rasterised at that factor, so `scale: 1.5` is a true
1920×1080 capture of the 1280×720 stage, not an upscale (2 =
2560×1440). Portrait projects (`"stage": "portrait"`) capture at
720×1280, so scale 1.5 gives exactly 1080×1920. Element `keys` are
never polished (see *Position keyframes*).
**Motion blur:** both render tools accept `blur` (default 0 = off;
2–6 = sub-frames per output frame). The virtual clock steps in
`1/(fps × blur)` increments and every sub-frame is captured; the
encoder averages each trailing group with ffmpeg `tmix` (the GSAP
lane's proven recipe), so fast elements smear across their shutter
window instead of strobing. `blur: 0` renders through the exact
pre-blur code path, byte-identical to before. Cost scales with the
sub-frame count; the result reports `blur` and `subFrames`.
**Post finish:** when the project carries a `post` chain (see *Post
finish* above), the encode applies grade → bloom → grain after the
scale (and after `tmix` when blur is on). With no post, the encode
command is byte-identical to the pre-polish lane; the result reports
the effective chain under `post`.
**Audio:** both render tools accept `audio` (default `true`). When
the project carries an audio track, the file is muxed into the
finished MP4 in a separate pass after the encode — AAC 160k at the
track's `offset`, the video duration governing (the audio is padded
with silence or trimmed to it, never `-shortest`). The video stream
is copied bit-exact in that pass, so with no audio (or
`audio: false`) the output is byte-identical to the silent lane.
The `src` resolves relative to the motion file, then the playground
folder. The result reports the mux under `audio` (`null` when not
applicable; `{muxed: false, reason}` when the file was not found).
Rendering never uses screen recording or real-time playback; the same
motion file always produces the same frames. See `mcp/README.md` for
the full pipeline and measured timings.

## Timing-map importer (Ugoki wave)

`motiq_import_timing` (and the standalone CLI
`mcp/timing_import.py`) converts a word/line **timing map** —
whisper-style JSON with `segments[]` (`start`/`end`/`text`, optional
per-word timings) or a flat `words[]` list (lines split on pauses
longer than `gap`) — into a MOTIQ motion file whose timeline is
generated from the timings:

- one caption text element per line, visible exactly `[start, end]`;
- one `lyrichl` FX clip per line targeted at that element, so the
  word-highlight pace is the line's real span;
- one background segment per line (alternating dark shades) — the
  segment boundaries are hard **cuts on the line boundaries**;
- the stage word is hidden via `ui.wordColor: 'transparent'`.

Styles: `captions` (lower-third lines, landscape) and `display`
(big centre lines, portrait). Options: `accent`, `theme`, `tail`
(seconds after the last line). Timelines clamp to the usual 5–30s;
lines past 30s are dropped and counted in the report. Change one
line in the timing file, re-import, and the whole sequence
re-renders — the import is a pure function of the input.

```bash
python3 mcp/timing_import.py timing.json -o project.motiq.json \
    --style captions --accent '#ff7d1f'
```
