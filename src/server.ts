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
  { name: 'generate_music', description: 'Loopable chiptune track: Grok-text → NES pattern → synth (+ optional DSP).', inputSchema: { type: 'object', properties: { brief: { type: 'string' }, bars: { type: 'number' }, dspPreset: { type: 'string' }, name: { type: 'string' } }, required: ['brief'] } },
  { name: 'apply_audio_dsp', description: 'Apply a shared DSP preset to an existing audio file (voice/sfx/music).', inputSchema: { type: 'object', properties: { audioPath: { type: 'string' }, preset: { type: 'string' }, name: { type: 'string' } }, required: ['audioPath', 'preset'] } },
  { name: 'list_dsp_presets', description: 'List the shared audio DSP presets.', inputSchema: { type: 'object', properties: {} } },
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
      default: throw new Error(`unknown tool: ${name}`);
    }
    return { content: [{ type: 'text', text: JSON.stringify(result, null, 2) }] };
  } catch (e: any) {
    return { content: [{ type: 'text', text: `Error: ${e.message}` }], isError: true };
  }
});

await server.connect(new StdioServerTransport());
console.error('grok-game-mcp ready (out:', core.outDir() + ')');
