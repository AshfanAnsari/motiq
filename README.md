# MOTIQ

**Prompt-to-motion graphics.** Type a word, dress it with backgrounds,
motion paths and effects on a timeline, and export a finished motion
piece — a studio that lives in a single page (`index.html`), plus a
Python MCP server that lets an AI agent drive the whole studio
end to end.

**Live studio:** https://ashfanansari.github.io/motiq/

## MCP-first — best results when controlled by an AI agent

MOTIQ is built MCP-first: `mcp/server.py` exposes the studio as
**40 MCP tools** (set the word, lay down backgrounds, record motion
paths, clip effects onto ranges, play, screenshot, export the project
as a motion file, render it to MP4). A human can click through the
studio, but MOTIQ delivers its best results when controlled by an AI
agent — an AI can run the full motion-graphics pipeline end to end,
deterministically, through the tool surface. The server is hand-rolled
MCP over stdio (newline-delimited JSON-RPC 2.0) on the Python 3
standard library — no MCP SDK, no pip installs for the server itself.

## Architecture

```
MCP client ──JSON-RPC 2.0 / stdio──▶ mcp/server.py ──Playwright──▶ Chromium
                                                                      └─▶ window.__motiq (index.html)
```

- **The studio** (`index.html` + `components/`, `templates/`,
  `fonts/`, `audio/`, `vendor/`): the prompt-to-motion playground —
  word, timeline, ranges, elements, 26+ text-effect presets.
- **The contract**: every MCP tool maps onto the `window.__motiq` API
  documented in [`API.md`](API.md). Times are seconds (floats);
  positions are normalised 0–1 relative to the stage frame.
- **The server** (`mcp/server.py`): one persistent headless Chromium
  holds the page for the server's lifetime; the page is served by a
  tiny static server the MCP server starts itself on an ephemeral
  localhost port.
- **Support modules**: `mcp/motiq_polish.py` (the polish pass that
  adds motion-graphics feel), `mcp/timing_import.py`,
  `mcp/audio_analysis.py`.
- **Render doctrine: no screen recording.** Renders are file-based —
  the project state JSON is the *motion file*, the polish pass runs
  over it, and a virtual clock steps the page frame-by-frame at
  exactly 90 or 120 fps, so renders are deterministic.

## Run it

**Studio only:** open `index.html` in a browser, or serve the folder
(`python3 -m http.server`) — it is a static site (this repo is also
the GitHub Pages source).

**MCP server:**

```bash
python3 mcp/server.py   # stdio; needs Playwright + Chromium for the page side
```

**Tests** (end-to-end proofs that spawn the real server and drive the
real page; they need Playwright, Chromium and ffmpeg):

```bash
python3 mcp/test_session.py   # session flow: build a piece, screenshot, render
python3 mcp/test_render.py    # render lane: determinism double-render + frame checks
```

Each exits 0 only if every step passes and writes its artefacts next
to itself (git-ignored).

## Layout

| Path | What |
| --- | --- |
| `index.html` | The studio (single-page app; also the Pages site) |
| `API.md` | The `window.__motiq` page API — the MCP contract |
| `mcp/server.py` | The MCP server (40 tools, stdio JSON-RPC) |
| `mcp/motiq_polish.py`, `mcp/timing_import.py`, `mcp/audio_analysis.py` | Render/polish support |
| `mcp/test_session.py`, `mcp/test_render.py` | End-to-end proofs |
| `mcp/README.md` | Server deep-dive |

Built from scratch by Vitrine Labs.
