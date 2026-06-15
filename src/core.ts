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
import { removeBackground, alphaFromLuminance } from '../tooling/imagegen/pipeline/removeBg.ts';
import { downscale } from '../tooling/imagegen/pipeline/downscale.ts';
import { packSheet } from '../tooling/imagegen/pipeline/packSheet.ts';
import { sliceGrid, autocropRecenter, pickMarkerColor, compositeCell } from '../tooling/imagegen/pipeline/spriteSheet.ts';
import { normalizeExportFormats } from '../tooling/imagegen/pipeline/exporters.ts';
import { makeSeamless } from '../tooling/imagegen/pipeline/seamless.ts';
import { quantizeBuffer } from '../tooling/imagegen/pipeline/quantize.ts';
import { synthesizeSpeech } from '../tooling/audiogen/providers/xai-tts.ts';
import { completeJson } from '../tooling/audiogen/providers/xai-text.ts';
import { renderSfxr } from '../tooling/audiogen/sfx/sfxr.ts';
import { renderChiptune } from '../tooling/audiogen/music/chiptune.ts';
import { patternToMidi } from '../tooling/audiogen/music/midi.ts';
import { transcodeAudio } from '../tooling/audiogen/transcode.ts';
import { applyChain, listPresets } from '../tooling/audiogen/dsp.ts';
import { outDir } from './paths.ts';
import { loadStyle, applyStyleToPrompt, setStyle, type ProjectStyle } from './style.ts';

export { outDir };
export { loadStyle, setStyle, type ProjectStyle };
const slug = (s: string) => s.replace(/[^a-z0-9]+/gi, '-').replace(/^-+|-+$/g, '').toLowerCase() || 'asset';
async function save(name: string, buf: Buffer): Promise<string> {
  const dir = outDir(); await mkdir(dir, { recursive: true });
  const p = join(dir, name); await writeFile(p, buf); return p;
}

export async function generateImage(prompt: string, o: { name?: string; task?: any; resolution?: '1k' | '2k'; aspectRatio?: string } = {}) {
  const style = await loadStyle();
  const r = await xaiProvider.generate(applyStyleToPrompt(applyTaskPreset(prompt, o.task), style), { task: o.task, resolution: o.resolution ?? '2k', aspectRatio: o.aspectRatio, outDir: '', basename: '' });
  const g = r.images[0];
  const buf = g.bytes ? Buffer.from(g.bytes) : Buffer.from(await (await fetch(g.url!)).arrayBuffer());
  const path = await save(`${slug(o.name || prompt.slice(0, 40))}.${g.mimeType.includes('png') ? 'png' : 'jpg'}`, buf);
  return { path, costUsd: r.costUsd, model: r.model };
}

/** Directional animation sheet: grid of frozen poses on turntable pedestals → orbit → key/slice/pack. */
export async function generateSpriteSheet(o: { character: string; animation: string; frames?: number; angles?: number; fps?: number; name?: string; exportFormat?: string | string[]; seedImagePath?: string; palette?: string[] }) {
  if (!(await hasFfmpeg())) throw new Error('ffmpeg required');
  const frames = Math.max(2, Math.min(8, o.frames ?? 6));
  const angles = Math.max(2, Math.min(16, o.angles ?? 8));
  const cols = Math.min(6, frames), rows = Math.ceil(frames / cols);
  const gridDesc = rows > 1 ? `${rows} rows and ${cols} columns` : `a single row of ${cols}`;
  const seedPrompt = `a 2D game sprite sheet: ${gridDesc} of identical ${o.character} figures (${frames} total), evenly spaced with WIDE empty gaps, each on its OWN small round solid cyan turntable pedestal disc, each a different sequential frame of ${o.animation} (seamless loop), all identical size on a common baseline, NO text NO labels NO grid lines, flat solid chroma green background #00b140`;
  // optional character-lock via img2img reference
  let referenceImage: string | undefined;
  if (o.seedImagePath) { const b = await readFile(o.seedImagePath); referenceImage = `data:image/png;base64,${b.toString('base64')}`; }
  const style = await loadStyle();
  const palette = o.palette ?? style.palette;
  const seed = await xaiProvider.generate(applyStyleToPrompt(seedPrompt, style), { resolution: '2k', outDir: '', basename: '', referenceImage });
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
    for (let p = 0; p < frames; p++) {
      let cell = await autocropRecenter(sliced[p] ?? sliced[sliced.length - 1], 96, 128);
      if (palette?.length) cell = await quantizeBuffer(cell, palette);
      cells.push(cell);
    }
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
  const style = await loadStyle();
  const tts = await synthesizeSpeech(text, { voiceId: o.voiceId ?? style.voiceId, speed: o.speed, codec });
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

export async function generateMusic(brief: string, o: { bars?: number; dspPreset?: string; name?: string; format?: 'wav' | 'ogg' | 'mp3'; midi?: boolean } = {}) {
  const bars = Math.max(1, Math.min(16, o.bars ?? 4));
  const format = o.format ?? 'ogg';
  const sys = `Output JSON {bpm,beats,masterVol,channels:[{wave:'square'|'triangle'|'saw'|'noise',duty?,notes:[{note:'C4'|midi,start,dur,vol?}]}]}. Compose a ${bars}-bar (${bars * 4} beat) LOOPABLE NES chiptune (square lead + triangle bass + optional noise) for the brief. ONLY JSON.`;
  const pat = await completeJson<any>(sys, brief);
  pat.beats = pat.beats ?? bars * 4;
  let buf: Buffer = renderChiptune(pat);
  if (o.dspPreset) buf = await applyChain(buf, { preset: o.dspPreset, codec: 'wav' });
  buf = await transcodeAudio(buf, format);
  const base = slug(o.name || brief.slice(0, 32));
  const path = await save(`${base}.${format}`, buf);
  let midiPath: string | undefined;
  if (o.midi !== false) midiPath = await save(`${base}.mid`, patternToMidi(pat));
  return { path, midiPath, bpm: pat.bpm };
}

export async function applyAudioDsp(audioPath: string, preset: string, o: { name?: string } = {}) {
  const codec = audioPath.endsWith('.wav') ? 'wav' : 'mp3';
  const buf = await applyChain(await readFile(audioPath), { preset, codec });
  return { path: await save(`${slug(o.name || preset)}.${codec}`, buf), preset };
}

export function dspPresets(): string[] { return listPresets(); }

/** Catalog everything in the output dir (for an agent/engine to consume) + write index.json. */
export async function listAssets(): Promise<any> {
  const { readdir } = await import('node:fs/promises');
  const dir = outDir();
  let files: string[] = [];
  try { files = await readdir(dir); } catch { return { images: [], sheets: [], audio: [], midi: [], packs: [], characters: [] }; }
  const names = new Set(files);
  const cat: any = { images: [], sheets: [], audio: [], midi: [], packs: [], characters: [] };
  for (const f of files) {
    const e = f.toLowerCase().slice(f.lastIndexOf('.'));
    if (['.png', '.jpg', '.jpeg', '.gif', '.webp'].includes(e)) {
      (names.has(f.replace(/\.[^.]+$/, '') + '.json') ? cat.sheets : cat.images).push(f);
    } else if (['.mp3', '.wav', '.ogg'].includes(e)) cat.audio.push(f);
    else if (e === '.mid') cat.midi.push(f);
    else if (e === '.json' && f.endsWith('-pack.json')) cat.packs.push(f);
  }
  try { for (const c of await readdir(join(dir, 'characters'))) if (c.endsWith('.json')) cat.characters.push(`characters/${c}`); } catch { /* none */ }
  cat.outDir = dir;
  await save('index.json', Buffer.from(JSON.stringify(cat, null, 2)));
  return cat;
}

/** Effect animation sheet (chroma or luminance key for glow). */
export async function generateVfx(prompt: string, o: { frames?: number; fps?: number; keyMode?: 'chroma' | 'luminance'; pixelHeight?: number; loop?: boolean; name?: string; exportFormat?: string | string[]; palette?: string[] } = {}) {
  if (!(await hasFfmpeg())) throw new Error('ffmpeg required');
  const keyMode = o.keyMode === 'luminance' ? 'luminance' : 'chroma';
  const bg = keyMode === 'luminance' ? 'pure flat solid black background #000000' : 'flat solid chroma green background #00b140';
  const style = await loadStyle();
  const palette = o.palette ?? style.palette;
  const seed = await xaiProvider.generate(applyStyleToPrompt(`${prompt}, a ${o.loop === false ? 'one-shot' : 'seamlessly looping'} 2D game visual effect, centered, ${bg}, no characters no scenery just the effect`, style), { resolution: '2k', outDir: '', basename: '' });
  const s0 = seed.images[0];
  const seedBuf = s0.bytes ? Buffer.from(s0.bytes) : Buffer.from(await (await fetch(s0.url!)).arrayBuffer());
  const vid = await generateVideo(`${prompt}, the effect animates and ${o.loop === false ? 'plays once' : 'loops seamlessly'}, ${bg}, only the effect moves`, { seedImageUrl: `data:${s0.mimeType};base64,${seedBuf.toString('base64')}` });
  const frames = Math.max(2, Math.min(32, o.frames ?? 8));
  const raw = await extractFrames(vid.bytes, { count: frames });
  const cells: Buffer[] = [];
  for (const f of raw) {
    let c = keyMode === 'luminance' ? await alphaFromLuminance(f, {}) : await removeBackground(f, { keyColor: '#00b140', tolerance: 100 });
    c = await downscale(c, { pixelHeight: o.pixelHeight ?? 128 });
    if (palette?.length && keyMode !== 'luminance') c = await quantizeBuffer(c, palette);
    cells.push(c);
  }
  const tmp = await mkdtempDir();
  try {
    const packed = await packSheet(cells, { columns: undefined, fps: o.fps ?? 16, outPath: join(tmp, 'vfx.png'), exportFormats: normalizeExportFormats(o.exportFormat) });
    const base = slug(o.name || prompt.slice(0, 32));
    const atlasPath = await save(`${base}-vfx.png`, await readFile(packed.atlasPath));
    await save(`${base}-vfx.json`, Buffer.from(JSON.stringify(packed.manifest, null, 2)));
    return { atlasPath, frameCount: cells.length, keyMode, costUsd: vid.costUsd + seed.costUsd };
  } finally { await rm(tmp, { recursive: true, force: true }).catch(() => {}); }
}

/** Seamless tileset packed into a tilesheet. */
export async function generateTileset(o: { prompt?: string; tiles?: string[]; tileSize?: number; columns?: number; heal?: boolean; name?: string; palette?: string[] }) {
  const descs = (o.tiles && o.tiles.length) ? o.tiles : (o.prompt ? [o.prompt] : []);
  if (!descs.length) throw new Error('provide prompt or tiles[]');
  const tileSize = o.tileSize ?? 32;
  const style = await loadStyle();
  const palette = o.palette ?? style.palette;
  const cells: Buffer[] = [];
  for (const d of descs) {
    const gen = await xaiProvider.generate(applyStyleToPrompt(`${d}, a seamless tileable game terrain texture tile, edges wrap on all sides, top-down, no border, fills the frame, square`, style), { resolution: '2k', outDir: '', basename: '' });
    const g = gen.images[0];
    let buf: Buffer = g.bytes ? Buffer.from(g.bytes) : Buffer.from(await (await fetch(g.url!)).arrayBuffer());
    if (o.heal !== false) buf = await makeSeamless(buf, { axis: 'both' });
    buf = await downscale(buf, { pixelHeight: tileSize });
    if (palette?.length) buf = await quantizeBuffer(buf, palette);
    cells.push(buf);
  }
  const tmp = await mkdtempDir();
  try {
    const packed = await packSheet(cells, { columns: o.columns ?? Math.min(8, cells.length), fps: 0, outPath: join(tmp, 'tileset.png') });
    const base = slug(o.name || descs[0].slice(0, 24));
    const atlasPath = await save(`${base}-tileset.png`, await readFile(packed.atlasPath));
    const m = packed.manifest;
    await save(`${base}-tileset.json`, Buffer.from(JSON.stringify({ tilewidth: m.frameWidth, tileheight: m.frameHeight, columns: m.columns, tilecount: m.count, image: `${base}-tileset.png`, tiles: m.frames }, null, 2)));
    return { atlasPath, tileCount: cells.length };
  } finally { await rm(tmp, { recursive: true, force: true }).catch(() => {}); }
}

/** Scene background; optional horizontal-seamless base + transparent parallax layers. */
export async function generateBackground(o: { prompt: string; aspectRatio?: string; tileableX?: boolean; layers?: string[]; pixelHeight?: number; name?: string; palette?: string[] }) {
  const aspect = o.aspectRatio ?? '16:9';
  const specs = [{ desc: `${o.prompt}, full game scene background, wide establishing shot`, transparent: false, tag: 'base' },
    ...(o.layers ?? []).map((l, i) => ({ desc: `${o.prompt}, ${l}, parallax foreground layer, isolated elements only, flat solid chroma green background #00b140`, transparent: true, tag: `layer${i + 1}` }))];
  const style = await loadStyle();
  const palette = o.palette ?? style.palette;
  const out: string[] = []; let cost = 0;
  for (const s of specs) {
    const gen = await xaiProvider.generate(applyStyleToPrompt(s.desc, style), { aspectRatio: aspect, resolution: '2k', outDir: '', basename: '' });
    cost += gen.costUsd; const g = gen.images[0];
    let buf: Buffer = g.bytes ? Buffer.from(g.bytes) : Buffer.from(await (await fetch(g.url!)).arrayBuffer());
    if (s.transparent) buf = await removeBackground(buf, { keyColor: '#00b140', tolerance: 100 });
    else if (o.tileableX) buf = await makeSeamless(buf, { axis: 'x' });
    if (o.pixelHeight) buf = await downscale(buf, { pixelHeight: o.pixelHeight });
    if (palette?.length) buf = await quantizeBuffer(buf, palette);
    out.push(await save(`${slug(o.name || o.prompt.slice(0, 20))}-${s.tag}.png`, buf));
  }
  return { layers: out, costUsd: cost };
}

// --- characters ---
const ACTION_PRESETS: Record<string, string[]> = {
  fighter: ['idle', 'walk', 'attack', 'block', 'hit', 'KO'],
  platformer: ['idle', 'run', 'jump', 'fall', 'hurt'],
  topdown: ['idle', 'walk', 'attack', 'hurt', 'die'],
};
export function resolveActions(actions?: string[], preset?: string): string[] {
  const merged = [...(preset && ACTION_PRESETS[preset] ? ACTION_PRESETS[preset] : []), ...(actions ?? [])].map((a) => String(a).trim()).filter(Boolean);
  return [...new Set(merged)];
}

export async function defineCharacter(o: { name: string; description?: string; referenceImagePath?: string; palette?: string[]; generateReference?: boolean }) {
  let ref = o.referenceImagePath;
  if (!ref && o.description && o.generateReference !== false) {
    const gen = await generateImage(`${o.description}, full body, neutral T-pose facing forward, centered, character reference, flat solid chroma green background #00b140, no ground`, { name: `${slug(o.name)}-reference` });
    ref = gen.path;
  }
  const def = { name: o.name, description: o.description, referenceImagePath: ref, palette: o.palette };
  await save(`characters/${slug(o.name)}.json`, Buffer.from(JSON.stringify(def, null, 2)));
  return def;
}

export async function generateCharacterAnimations(o: { character: string; actions?: string[]; preset?: string; frames?: number; angles?: number; fps?: number; exportFormat?: string | string[] }) {
  let def: any;
  try { def = JSON.parse(await readFile(join(outDir(), 'characters', `${slug(o.character)}.json`), 'utf-8')); }
  catch { throw new Error(`character not found: ${o.character} (define_character first)`); }
  const actions = resolveActions(o.actions, o.preset);
  if (!actions.length) throw new Error('no actions (pass actions[] and/or preset fighter|platformer|topdown)');
  const sheets: any[] = []; let cost = 0;
  for (const action of actions) {
    const r = await generateSpriteSheet({ character: def.description || def.name, animation: action, seedImagePath: def.referenceImagePath, palette: def.palette, frames: o.frames, angles: o.angles, fps: o.fps, exportFormat: o.exportFormat, name: `${slug(def.name)}-${action}` });
    cost += r.costUsd; sheets.push({ action, atlasPath: r.atlasPath });
  }
  return { character: def.name, actions, sheets, totalCostUsd: cost };
}

// --- cost / budget ---
const UNIT = { image: 0.07, video: 0.40, tts_per_char: 4.2e-6 };
export function estimateCost(op: string, p: Record<string, any> = {}): { usd: number; breakdown: string } {
  const n = (v: any, d: number) => (typeof v === 'number' && v > 0 ? v : d);
  switch (op) {
    case 'image': case 'prop': return { usd: UNIT.image, breakdown: '1 image' };
    case 'vfx': case 'sprite_animation': return { usd: UNIT.video, breakdown: '1 video' };
    case 'sprite_sheet': return { usd: UNIT.image + UNIT.video, breakdown: '1 image + 1 video' };
    case 'character_animations': { const a = n(p.actions, 1); return { usd: a * (UNIT.image + UNIT.video), breakdown: `${a} actions × (image+video)` }; }
    case 'tileset': { const t = n(p.tiles, 1); return { usd: t * UNIT.image, breakdown: `${t} tiles` }; }
    case 'background': { const l = 1 + n(p.layers, 0); return { usd: l * UNIT.image, breakdown: `${l} layer(s)` }; }
    case 'voiceover': { const c = n(p.chars, 50); return { usd: c * UNIT.tts_per_char, breakdown: `${c} chars` }; }
    default: return { usd: 0, breakdown: 'unknown op' };
  }
}

/** Replace one cell of a packed sheet with a replacement image (rect or manifest cellIndex). */
export async function replaceSheetCell(o: { sheetPath: string; replacementPath: string; cellIndex?: number; rect?: { x: number; y: number; w: number; h: number }; name?: string }) {
  let rect = o.rect;
  if (!rect && typeof o.cellIndex === 'number') {
    try {
      const m = JSON.parse(await readFile(o.sheetPath.replace(/\.[^.]+$/, '') + '.json', 'utf-8'));
      const fr = (m.frames || m.tiles || [])[o.cellIndex];
      if (fr) rect = { x: fr.x, y: fr.y, w: fr.w, h: fr.h };
    } catch { /* no manifest */ }
  }
  if (!rect) throw new Error('provide rect {x,y,w,h} or a resolvable cellIndex');
  const out = await compositeCell(await readFile(o.sheetPath), await readFile(o.replacementPath), rect);
  return { path: await save(`${slug(o.name || 'patched')}.png`, out), rect };
}

/**
 * THE killer demo: one brief → a whole cohesive game's asset pack. Grok-text designs a
 * GAME SPEC (style + characters/animations + tilesets + backgrounds + sfx + music + VO),
 * then we set the project style and generate everything. dryRun (DEFAULT true) returns the
 * plan + a cost estimate without spending — flip dryRun:false to build it.
 */
export async function generateGamePack(o: { brief: string; name?: string; dryRun?: boolean; frames?: number; angles?: number; model?: string }) {
  const dry = o.dryRun !== false;
  const sys = `You are a game art director. From a game brief, output JSON: {
  "style": { "palette": ["#hex", ...6-12], "stylePromptFragment": "short aesthetic phrase", "voiceId": "eve|ara|rex|sal|leo" },
  "characters": [ { "name": "...", "description": "...", "actions": ["idle","walk","attack","hit"] } ],   // 1-2 characters
  "tilesets": [ "terrain description", ... ],     // 1-3 tiles
  "backgrounds": [ "scene description" ],          // 1
  "sfx": [ "coin pickup", "jump", "hit", ... ],   // 4-8
  "music": [ "track brief" ],                      // 1-2
  "voiceovers": [ { "text": "Round one. Fight!", "dspPreset": "epic-announcer" } ]  // 1-3
}. Design a COHESIVE set for the brief (one consistent style). Keep counts modest. ONLY JSON.`;
  const spec = await completeJson<any>(sys, o.brief, { model: o.model });

  // cost estimate from the spec
  const charActions = (spec.characters || []).reduce((n: number, c: any) => n + (c.actions?.length || 0), 0);
  const est =
    estimateCost('character_animations', { actions: charActions }).usd +
    (spec.characters || []).length * estimateCost('image').usd + // reference images
    estimateCost('tileset', { tiles: (spec.tilesets || []).length }).usd +
    estimateCost('background', { layers: 0 }).usd * (spec.backgrounds || []).length +
    (spec.sfx || []).length * 0 + // sfx are text-only (negligible)
    (spec.music || []).length * 0 +
    (spec.voiceovers || []).reduce((n: number, v: any) => n + estimateCost('voiceover', { chars: (v.text || '').length }).usd, 0);

  if (dry) return { dryRun: true, spec, estimatedCostUsd: Math.round(est * 100) / 100, note: 'Re-run with dryRun:false to generate this pack.' };

  if (spec.style) await setStyle(spec.style);
  const pack: any = { brief: o.brief, style: spec.style, characters: [], tilesets: [], backgrounds: [], sfx: [], music: [], voiceovers: [] };
  for (const c of spec.characters || []) {
    await defineCharacter({ name: c.name, description: c.description });
    const r = await generateCharacterAnimations({ character: c.name, actions: c.actions, frames: o.frames, angles: o.angles });
    pack.characters.push({ name: c.name, sheets: r.sheets });
  }
  for (const t of spec.tilesets || []) pack.tilesets.push(await generateTileset({ prompt: t }));
  for (const b of spec.backgrounds || []) pack.backgrounds.push(await generateBackground({ prompt: b }));
  for (const s of spec.sfx || []) pack.sfx.push(await generateSfx(s));
  for (const m of spec.music || []) pack.music.push(await generateMusic(typeof m === 'string' ? m : m.brief));
  for (const v of spec.voiceovers || []) pack.voiceovers.push(await generateVoiceover(v.text, { dspPreset: v.dspPreset }));
  await save(`${slug(o.name || o.brief.slice(0, 24))}-pack.json`, Buffer.from(JSON.stringify(pack, null, 2)));
  return { dryRun: false, pack, outDir: outDir() };
}

async function mkdtempDir(): Promise<string> {
  const { mkdtemp } = await import('node:fs/promises');
  return mkdtemp(join(tmpdir(), 'ggm-'));
}
