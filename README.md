# grok-game-mcp

A standalone **MCP server** for Grok-powered **game-asset generation** — sprites,
directional animation sheets, voiceover, SFX, and chiptune music. Extracted from the
`claude-mermaid-collab` dogfood into a self-contained project (only dependency on Grok is
an API key; rendering is pure-TS via **jimp** + **ffmpeg**, both bundled).

## Setup

```bash
bun install
export XAI_API_KEY=xai-...        # or put it in ./config.json or ~/.grok-game-mcp/config.json
```

Run the MCP server (stdio):

```bash
bun run src/server.ts            # artifacts → ./out (override with GROK_GAME_OUT)
```

Register it with any MCP client (e.g. Claude) as a stdio server running `bun run src/server.ts`.

## Tools

| Tool | What it makes |
| --- | --- |
| `generate_image` | a still image (Grok Imagine) |
| `generate_sprite_sheet` | directional animation sheet: `{character, animation, frames, angles}` → packed `[angles×frames]` transparent atlas + manifest + engine exports (Aseprite/Phaser/Godot) |
| `generate_voiceover` | Grok TTS (voices eve/ara/rex/sal/leo) + optional shared DSP preset |
| `generate_sfx` | retro SFX — Grok-text picks sfxr params → pure-JS synth |
| `generate_music` | loopable NES-style chiptune — Grok-text composes → pure-JS synth |
| `apply_audio_dsp` | apply a shared DSP/effect preset to any audio file (same presets for voice/SFX/music) |
| `list_dsp_presets` | the shared audio DSP presets |

## How it works (the patterns)

- **Grok decides, our code renders.** Grok generates the image/video/voice or, for SFX/music,
  the *parameters/score* (sfxr params, chiptune pattern); pure-TS synthesizes the audio.
- **Sprite sheets** use the turntable trick: a grid of frozen poses on cyan pedestals →
  one Grok-video orbit rotates every cell in place → frames keyed + sliced + packed.
- **Shared audio DSP** (ffmpeg filterchains) applies uniformly to voice, SFX, and music
  (epic-announcer, ice-demon, robot-8bit, bitcrush, …).

## Architecture

- `tooling/imagegen` — image/video/sprite pipeline (jimp + ffmpeg). Provider-agnostic, xAI-first.
- `tooling/audiogen` — TTS provider, sfxr synth, chiptune synth, shared DSP.
- `tooling/config.ts` — secret access (env → config.json).
- `src/core.ts` — standalone generators that write artifacts to `out/`.
- `src/server.ts` — the MCP server.

## Status / roadmap

Ported & working: image, sprite sheet, voiceover (+DSP), SFX, music, apply-audio-dsp.
Still to port from the collab routes into standalone `core` (the orchestration glue lives
there): `generate_vfx`, `generate_tileset`, `generate_background`, character asset + batch,
cost/budget, per-cell replace. The underlying `tooling/` primitives for all of these are
already present here.
