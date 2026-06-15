/**
 * Standalone game-asset generators — wrap the tooling/ primitives and write artifacts to
 * an output directory (no collab session/artifact-manager dependency). Used by the MCP
 * server + CLI. Mirrors the orchestrations proven in the collab dogfood.
 */
import { mkdir, writeFile, readFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { tmpdir } from 'node:os';
import { xaiProvider } from '../tooling/imagegen/providers/xai.ts';
import { applyTaskPreset } from '../tooling/imagegen/prompts.ts';
import { generateVideo } from '../tooling/imagegen/providers/xai-video.ts';
import { extractFrames, hasFfmpeg } from '../tooling/imagegen/pipeline/frames.ts';
import { removeBackground } from '../tooling/imagegen/pipeline/removeBg.ts';
import { downscale } from '../tooling/imagegen/pipeline/downscale.ts';
import { packSheet } from '../tooling/imagegen/pipeline/packSheet.ts';
import { sliceGrid, autocropRecenter, pickMarkerColor } from '../tooling/imagegen/pipeline/spriteSheet.ts';
import { normalizeExportFormats } from '../tooling/imagegen/pipeline/exporters.ts';
import { synthesizeSpeech } from '../tooling/audiogen/providers/xai-tts.ts';
import { completeJson } from '../tooling/audiogen/providers/xai-text.ts';
import { renderSfxr } from '../tooling/audiogen/sfx/sfxr.ts';
import { renderChiptune } from '../tooling/audiogen/music/chiptune.ts';
import { applyChain, listPresets } from '../tooling/audiogen/dsp.ts';

export function outDir(): string { return process.env.GROK_GAME_OUT || join(process.cwd(), 'out'); }
const slug = (s: string) => s.replace(/[^a-z0-9]+/gi, '-').replace(/^-+|-+$/g, '').toLowerCase() || 'asset';
async function save(name: string, buf: Buffer): Promise<string> {
  const dir = outDir(); await mkdir(dir, { recursive: true });
  const p = join(dir, name); await writeFile(p, buf); return p;
}

export async function generateImage(prompt: string, o: { name?: string; task?: any; resolution?: '1k' | '2k'; aspectRatio?: string } = {}) {
  const r = await xaiProvider.generate(applyTaskPreset(prompt, o.task), { task: o.task, resolution: o.resolution ?? '2k', aspectRatio: o.aspectRatio, outDir: '', basename: '' });
  const g = r.images[0];
  const buf = g.bytes ? Buffer.from(g.bytes) : Buffer.from(await (await fetch(g.url!)).arrayBuffer());
  const path = await save(`${slug(o.name || prompt.slice(0, 40))}.${g.mimeType.includes('png') ? 'png' : 'jpg'}`, buf);
  return { path, costUsd: r.costUsd, model: r.model };
}

/** Directional animation sheet: grid of frozen poses on turntable pedestals → orbit → key/slice/pack. */
export async function generateSpriteSheet(o: { character: string; animation: string; frames?: number; angles?: number; fps?: number; name?: string; exportFormat?: string | string[] }) {
  if (!(await hasFfmpeg())) throw new Error('ffmpeg required');
  const frames = Math.max(2, Math.min(8, o.frames ?? 6));
  const angles = Math.max(2, Math.min(16, o.angles ?? 8));
  const cols = Math.min(6, frames), rows = Math.ceil(frames / cols);
  const gridDesc = rows > 1 ? `${rows} rows and ${cols} columns` : `a single row of ${cols}`;
  const seedPrompt = `a 2D game sprite sheet: ${gridDesc} of identical ${o.character} figures (${frames} total), evenly spaced with WIDE empty gaps, each on its OWN small round solid cyan turntable pedestal disc, each a different sequential frame of ${o.animation} (seamless loop), all identical size on a common baseline, NO text NO labels NO grid lines, flat solid chroma green background #00b140`;
  const seed = await xaiProvider.generate(seedPrompt, { resolution: '2k', outDir: '', basename: '' });
  const s0 = seed.images[0];
  const seedBuf = s0.bytes ? Buffer.from(s0.bytes) : Buffer.from(await (await fetch(s0.url!)).arrayBuffer());
  const marker = await pickMarkerColor(seedBuf).catch(() => ({ name: 'cyan', hex: '#00ecf8' }));
  const orbit = `${frames} frozen plastic action figures of ${o.character}, in ${gridDesc}, each on its OWN motorized turntable pedestal spinning in place; the figures are solid statues whose poses NEVER change, only the pedestals rotate, one full 360 revolution showing front/side/back; stay evenly spaced. Flat solid green background.`;
  const video = await generateVideo(orbit, { seedImageUrl: `data:${s0.mimeType};base64,${seedBuf.toString('base64')}` });
  const angleFrames = await extractFrames(video.bytes, { count: angles });
  const cells: Buffer[] = [];
  for (const af of angleFrames) {
    const keyed = await removeBackground(af, { keyColor: '#00b140', keyColors: [marker.hex, '#3cc6e6'], tolerance: 110 });
    const sliced = await sliceGrid(keyed, rows, cols);
    for (let p = 0; p < frames; p++) cells.push(await autocropRecenter(sliced[p] ?? sliced[sliced.length - 1], 96, 128));
  }
  const tmp = await mkdtempDir();
  try {
    const out = join(tmp, 'sheet.png');
    const packed = await packSheet(cells, { columns: frames, fps: o.fps ?? 12, outPath: out, exportFormats: normalizeExportFormats(o.exportFormat) });
    const base = slug(o.name || o.character);
    const atlasPath = await save(`${base}-sheet.png`, await readFile(packed.atlasPath));
    await save(`${base}-sheet.json`, Buffer.from(JSON.stringify({ ...packed.manifest, frames, angles, rows: angles, cols: frames }, null, 2)));
    return { atlasPath, frames, angles, costUsd: video.costUsd + seed.costUsd };
  } finally { await rm(tmp, { recursive: true, force: true }).catch(() => {}); }
}

export async function generateVoiceover(text: string, o: { voiceId?: string; speed?: number; dspPreset?: string; codec?: 'mp3' | 'wav'; name?: string } = {}) {
  const codec = o.codec ?? 'mp3';
  const tts = await synthesizeSpeech(text, { voiceId: o.voiceId, speed: o.speed, codec });
  let buf: Buffer = Buffer.from(tts.bytes);
  if (o.dspPreset) buf = await applyChain(buf, { preset: o.dspPreset, codec });
  const path = await save(`${slug(o.name || text.slice(0, 32))}.${codec}`, buf);
  return { path, voiceId: tts.voiceId, costUsd: tts.costUsd };
}

export async function generateSfx(description: string, o: { dspPreset?: string; name?: string } = {}) {
  const sys = `Output JSON sfxr params: wave('square'|'saw'|'sine'|'triangle'|'noise'),attack,sustain,punch,decay,freq,freqMin,slide(-1..1),deltaSlide,vibratoDepth,vibratoSpeed,arpMod(-1..1),arpSpeed,duty,dutySweep,lowpass,repeat,volume (0..1 unless noted). Match the description. ONLY JSON.`;
  const params = await completeJson<any>(sys, description);
  let buf: Buffer = renderSfxr(params);
  if (o.dspPreset) buf = await applyChain(buf, { preset: o.dspPreset, codec: 'wav' });
  return { path: await save(`${slug(o.name || description.slice(0, 32))}.wav`, buf), params };
}

export async function generateMusic(brief: string, o: { bars?: number; dspPreset?: string; name?: string } = {}) {
  const bars = Math.max(1, Math.min(16, o.bars ?? 4));
  const sys = `Output JSON {bpm,beats,masterVol,channels:[{wave:'square'|'triangle'|'saw'|'noise',duty?,notes:[{note:'C4'|midi,start,dur,vol?}]}]}. Compose a ${bars}-bar (${bars * 4} beat) LOOPABLE NES chiptune (square lead + triangle bass + optional noise) for the brief. ONLY JSON.`;
  const pat = await completeJson<any>(sys, brief);
  pat.beats = pat.beats ?? bars * 4;
  let buf: Buffer = renderChiptune(pat);
  if (o.dspPreset) buf = await applyChain(buf, { preset: o.dspPreset, codec: 'wav' });
  return { path: await save(`${slug(o.name || brief.slice(0, 32))}.wav`, buf), bpm: pat.bpm };
}

export async function applyAudioDsp(audioPath: string, preset: string, o: { name?: string } = {}) {
  const codec = audioPath.endsWith('.wav') ? 'wav' : 'mp3';
  const buf = await applyChain(await readFile(audioPath), { preset, codec });
  return { path: await save(`${slug(o.name || preset)}.${codec}`, buf), preset };
}

export function dspPresets(): string[] { return listPresets(); }

async function mkdtempDir(): Promise<string> {
  const { mkdtemp } = await import('node:fs/promises');
  return mkdtemp(join(tmpdir(), 'ggm-'));
}
