#!/usr/bin/env bun
/**
 * grok-game-mcp — a standalone MCP server exposing Grok-powered game-asset generation.
 * Artifacts are written to GROK_GAME_OUT (default ./out). Requires XAI_API_KEY (env or
 * config.json). ffmpeg/ffprobe are bundled via ffmpeg-static/ffprobe-static.
 */
import { Server } from '@modelcontextprotocol/sdk/server/index.js';
import { StdioServerTransport } from '@modelcontextprotocol/sdk/server/stdio.js';
import { CallToolRequestSchema, ListToolsRequestSchema } from '@modelcontextprotocol/sdk/types.js';
import * as core from './core.ts';

const tools = [
  { name: 'generate_image', description: 'Generate a still image via Grok Imagine.', inputSchema: { type: 'object', properties: { prompt: { type: 'string' }, name: { type: 'string' }, task: { type: 'string', enum: ['icon', 'sprite', 'concept', 'prop'] }, resolution: { type: 'string', enum: ['1k', '2k'] }, aspectRatio: { type: 'string' } }, required: ['prompt'] } },
  { name: 'generate_sprite_sheet', description: 'Directional animation sprite sheet: character + animation + frames + angles → packed [angles×frames] transparent atlas + manifest + engine exports. Needs ffmpeg.', inputSchema: { type: 'object', properties: { character: { type: 'string' }, animation: { type: 'string' }, frames: { type: 'number' }, angles: { type: 'number' }, fps: { type: 'number' }, name: { type: 'string' }, exportFormat: { type: 'string' } }, required: ['character', 'animation'] } },
  { name: 'generate_voiceover', description: 'Grok TTS voiceover (voices eve/ara/rex/sal/leo) + optional shared DSP preset.', inputSchema: { type: 'object', properties: { text: { type: 'string' }, voiceId: { type: 'string' }, speed: { type: 'number' }, dspPreset: { type: 'string' }, codec: { type: 'string', enum: ['mp3', 'wav'] }, name: { type: 'string' } }, required: ['text'] } },
  { name: 'generate_sfx', description: 'Retro SFX: Grok-text → sfxr params → synth (+ optional DSP).', inputSchema: { type: 'object', properties: { description: { type: 'string' }, dspPreset: { type: 'string' }, name: { type: 'string' } }, required: ['description'] } },
  { name: 'generate_music', description: 'Loopable chiptune track: Grok-text → NES pattern → synth. Exports OGG/MP3/WAV (default ogg) + a .mid sidecar (editable). Optional DSP/master preset.', inputSchema: { type: 'object', properties: { brief: { type: 'string' }, bars: { type: 'number' }, dspPreset: { type: 'string' }, format: { type: 'string', enum: ['wav', 'ogg', 'mp3'] }, midi: { type: 'boolean' }, name: { type: 'string' } }, required: ['brief'] } },
  { name: 'apply_audio_dsp', description: 'Apply a shared DSP preset to an existing audio file (voice/sfx/music).', inputSchema: { type: 'object', properties: { audioPath: { type: 'string' }, preset: { type: 'string' }, name: { type: 'string' } }, required: ['audioPath', 'preset'] } },
  { name: 'list_dsp_presets', description: 'List the shared audio DSP presets.', inputSchema: { type: 'object', properties: {} } },
  { name: 'list_assets', description: 'Catalog all generated assets in the output dir (images/sheets/audio/midi/packs/characters) and write index.json.', inputSchema: { type: 'object', properties: {} } },
  { name: 'generate_vfx', description: 'Effect animation sheet (explosion/spark/smoke): Grok video → keyed (chroma or luminance for glow) → packed atlas.', inputSchema: { type: 'object', properties: { prompt: { type: 'string' }, frames: { type: 'number' }, fps: { type: 'number' }, keyMode: { type: 'string', enum: ['chroma', 'luminance'] }, pixelHeight: { type: 'number' }, loop: { type: 'boolean' }, name: { type: 'string' }, exportFormat: { type: 'string' }, palette: { type: 'array', items: { type: 'string' } } }, required: ['prompt'] } },
  { name: 'generate_tileset', description: 'Seamless tileable tiles (prompt or tiles[]) packed into a tilesheet + manifest.', inputSchema: { type: 'object', properties: { prompt: { type: 'string' }, tiles: { type: 'array', items: { type: 'string' } }, tileSize: { type: 'number' }, columns: { type: 'number' }, heal: { type: 'boolean' }, name: { type: 'string' }, palette: { type: 'array', items: { type: 'string' } } } } },
  { name: 'generate_background', description: 'Scene background; optional horizontally-seamless base + transparent parallax layers.', inputSchema: { type: 'object', properties: { prompt: { type: 'string' }, aspectRatio: { type: 'string' }, tileableX: { type: 'boolean' }, layers: { type: 'array', items: { type: 'string' } }, pixelHeight: { type: 'number' }, name: { type: 'string' }, palette: { type: 'array', items: { type: 'string' } } }, required: ['prompt'] } },
  { name: 'define_character', description: 'Define a reusable character (name + description → locked reference image + optional palette).', inputSchema: { type: 'object', properties: { name: { type: 'string' }, description: { type: 'string' }, referenceImagePath: { type: 'string' }, palette: { type: 'array', items: { type: 'string' } }, generateReference: { type: 'boolean' } }, required: ['name'] } },
  { name: 'generate_character_animations', description: "Batch a character's animation set (actions[] and/or preset fighter|platformer|topdown) — one directional sheet each, identity-locked.", inputSchema: { type: 'object', properties: { character: { type: 'string' }, actions: { type: 'array', items: { type: 'string' } }, preset: { type: 'string' }, frames: { type: 'number' }, angles: { type: 'number' }, fps: { type: 'number' }, exportFormat: { type: 'string' } }, required: ['character'] } },
  { name: 'generate_game_pack', description: "THE one-shot: a game brief → a whole cohesive asset pack (style + characters/animations + tilesets + background + SFX + music + voiceover). dryRun (default TRUE) returns the plan + cost estimate; set dryRun:false to build it.", inputSchema: { type: 'object', properties: { brief: { type: 'string' }, name: { type: 'string' }, dryRun: { type: 'boolean' }, frames: { type: 'number' }, angles: { type: 'number' } }, required: ['brief'] } },
  { name: 'set_style', description: 'Set the project style applied to ALL assets for cohesion: palette (hex[]), stylePromptFragment (e.g. "16-bit SNES, muted earth tones"), voiceId. Persisted.', inputSchema: { type: 'object', properties: { palette: { type: 'array', items: { type: 'string' } }, stylePromptFragment: { type: 'string' }, voiceId: { type: 'string' } } } },
  { name: 'get_style', description: 'Read the current project style.', inputSchema: { type: 'object', properties: {} } },
  { name: 'estimate_cost', description: 'Preview the USD cost of an op (image|sprite_sheet|character_animations|vfx|tileset|background|voiceover).', inputSchema: { type: 'object', properties: { op: { type: 'string' }, params: { type: 'object' } }, required: ['op'] } },
  { name: 'replace_sheet_cell', description: 'Composite a replacement image into one cell of a sheet (rect or manifest cellIndex).', inputSchema: { type: 'object', properties: { sheetPath: { type: 'string' }, replacementPath: { type: 'string' }, cellIndex: { type: 'number' }, rect: { type: 'object' }, name: { type: 'string' } }, required: ['sheetPath', 'replacementPath'] } },
];

const server = new Server({ name: 'grok-game-mcp', version: '0.1.0' }, { capabilities: { tools: {} } });
server.setRequestHandler(ListToolsRequestSchema, async () => ({ tools }));
server.setRequestHandler(CallToolRequestSchema, async (req) => {
  const { name, arguments: a = {} } = req.params as { name: string; arguments?: any };
  try {
    let result: unknown;
    switch (name) {
      case 'generate_image': result = await core.generateImage(a.prompt, a); break;
      case 'generate_sprite_sheet': result = await core.generateSpriteSheet(a); break;
      case 'generate_voiceover': result = await core.generateVoiceover(a.text, a); break;
      case 'generate_sfx': result = await core.generateSfx(a.description, a); break;
      case 'generate_music': result = await core.generateMusic(a.brief, a); break;
      case 'apply_audio_dsp': result = await core.applyAudioDsp(a.audioPath, a.preset, a); break;
      case 'list_dsp_presets': result = { presets: core.dspPresets() }; break;
      case 'list_assets': result = await core.listAssets(); break;
      case 'generate_vfx': result = await core.generateVfx(a.prompt, a); break;
      case 'generate_tileset': result = await core.generateTileset(a); break;
      case 'generate_background': result = await core.generateBackground(a); break;
      case 'define_character': result = await core.defineCharacter(a); break;
      case 'generate_character_animations': result = await core.generateCharacterAnimations(a); break;
      case 'generate_game_pack': result = await core.generateGamePack(a); break;
      case 'set_style': result = await core.setStyle(a); break;
      case 'get_style': result = await core.loadStyle(); break;
      case 'estimate_cost': result = core.estimateCost(a.op, a.params || {}); break;
      case 'replace_sheet_cell': result = await core.replaceSheetCell(a); break;
      default: throw new Error(`unknown tool: ${name}`);
    }
    return { content: [{ type: 'text', text: JSON.stringify(result, null, 2) }] };
  } catch (e: any) {
    return { content: [{ type: 'text', text: `Error: ${e.message}` }], isError: true };
  }
});

await server.connect(new StdioServerTransport());
console.error('grok-game-mcp ready (out:', core.outDir() + ')');
