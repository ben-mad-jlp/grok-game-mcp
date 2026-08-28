/**
 * SPIKE — generation half of the 3D photogrammetry validation.
 * brief -> seed still on GREEN bg -> Grok orbit (1.5-preview, ultra-stable identity)
 * -> extract N frames -> per-frame COLMAP mask (object=255, bg=0).
 *
 * Outputs into spike/work/{images,masks}. Run: bun spike/gen-orbit.ts
 */
import { mkdir, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { Jimp } from 'jimp';
import { xaiProvider } from '../tooling/imagegen/providers/xai.ts';
import { generateVideo } from '../tooling/imagegen/providers/xai-video.ts';
import { extractFrames } from '../tooling/imagegen/pipeline/frames.ts';
import { removeBackground } from '../tooling/imagegen/pipeline/removeBg.ts';

const GREEN = '#00b140';
const BRIEF = 'a weathered wooden treasure chest with iron bands and a brass lock, lots of wood-grain and metal surface detail, closed lid';
const FRAME_COUNT = 48;
const WORK = join(import.meta.dir, 'work');

async function toMask(rgbaPng: Buffer, name: string): Promise<number> {
  // removeBackground returns RGBA with bg alpha=0. Threshold alpha -> binary COLMAP mask.
  const img = await Jimp.read(rgbaPng);
  const { width: w, height: h, data } = img.bitmap;
  const mask = new Jimp({ width: w, height: h, color: 0x000000ff });
  let kept = 0;
  for (let i = 0; i < w * h; i++) {
    const a = data[i * 4 + 3];
    const v = a >= 128 ? 255 : 0;
    if (v) kept++;
    const o = i * 4;
    mask.bitmap.data[o] = v; mask.bitmap.data[o + 1] = v; mask.bitmap.data[o + 2] = v; mask.bitmap.data[o + 3] = 255;
  }
  // COLMAP mask convention: <mask_path>/<image_filename>.png
  await writeFile(join(WORK, 'masks', `${name}.png`), await mask.getBuffer('image/png'));
  return kept / (w * h);
}

async function main() {
  await rm(WORK, { recursive: true, force: true }).catch(() => {});
  await mkdir(join(WORK, 'images'), { recursive: true });
  await mkdir(join(WORK, 'masks'), { recursive: true });

  console.log('[1/4] seed still on green bg…');
  const seedPrompt = `${BRIEF}, a single object centered in frame, even soft studio lighting, no shadow, filling most of the frame, photographed against a flat solid chroma green background ${GREEN}, no other objects, no text`;
  const seed = await xaiProvider.generate(seedPrompt, { resolution: '2k', outDir: '', basename: '' });
  const s0 = seed.images[0];
  const seedBuf = s0.bytes ? Buffer.from(s0.bytes) : Buffer.from(await (await fetch(s0.url!)).arrayBuffer());
  await writeFile(join(WORK, 'seed.png'), seedBuf);

  console.log('[2/4] orbit video (grok-imagine-video-1.5-preview)…');
  const orbit = `the treasure chest slowly rotates a full 360 degrees on a turntable, the object itself NEVER changes shape, one smooth continuous revolution, fixed camera, flat solid green background, even lighting`;
  const video = await generateVideo(orbit, {
    model: 'grok-imagine-video-1.5-preview',
    seedImageUrl: `data:${s0.mimeType};base64,${seedBuf.toString('base64')}`,
  });
  await writeFile(join(WORK, 'orbit.mp4'), Buffer.from(video.bytes));

  console.log(`[3/4] extract ${FRAME_COUNT} frames…`);
  const frames = await extractFrames(video.bytes, { count: FRAME_COUNT });

  console.log('[4/4] write images + masks…');
  const coverage: number[] = [];
  for (let i = 0; i < frames.length; i++) {
    const name = `frame${String(i + 1).padStart(4, '0')}.png`;
    await writeFile(join(WORK, 'images', name), frames[i]);
    const keyed = await removeBackground(frames[i], { keyColor: GREEN, tolerance: 110, edgeShrink: 2 });
    coverage.push(await toMask(keyed, name));
  }
  const avg = coverage.reduce((a, b) => a + b, 0) / coverage.length;
  console.log(`\nDONE. ${frames.length} frames. seed=$${seed.costUsd?.toFixed(3)} video=$${video.costUsd?.toFixed(3)}`);
  console.log(`mask coverage: avg ${(avg * 100).toFixed(1)}% of frame is object (min ${(Math.min(...coverage) * 100).toFixed(1)}%, max ${(Math.max(...coverage) * 100).toFixed(1)}%)`);
  console.log(`work dir: ${WORK}`);
}
main().catch((e) => { console.error(e); process.exit(1); });
