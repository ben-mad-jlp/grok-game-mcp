/** SPIKE — line-art / cel-shaded chest: flat colors + clean outlines (forgiving for the
 *  carve+texture pipeline). Writes 48 frames to spike/work_line/images/. Run: bun spike/gen-lineart.ts */
import { mkdir, writeFile, rm } from 'node:fs/promises';
import { join } from 'node:path';
import { xaiProvider } from '../tooling/imagegen/providers/xai.ts';
import { generateVideo } from '../tooling/imagegen/providers/xai-video.ts';
import { extractFrames } from '../tooling/imagegen/pipeline/frames.ts';

const WD = join(import.meta.dir, 'work_line');
const GREEN = '#00b140';
await rm(WD, { recursive: true, force: true }).catch(() => {});
await mkdir(join(WD, 'images'), { recursive: true });

const seedPrompt = `a treasure chest drawn in a clean flat cel-shaded cartoon style: bold dark brown OUTLINES, flat solid cream and warm-brown color fills with NO texture and NO gradients, simple dark iron bands and a simple round brass lock drawn as clean shapes, plank seams drawn as a few clean straight lines, minimal 2-tone shading, a single object centered and filling most of the frame, even lighting, flat solid chroma green background ${GREEN}, no other objects, no text`;
const seed = await xaiProvider.generate(seedPrompt, { resolution: '2k', outDir: '', basename: '' });
const s0 = seed.images[0];
const seedBuf = s0.bytes ? Buffer.from(s0.bytes) : Buffer.from(await (await fetch(s0.url!)).arrayBuffer());
await writeFile(join(WD, 'seed.png'), seedBuf);
console.log(`seed $${seed.costUsd?.toFixed(3)}`);

const orbit = `the cel-shaded cartoon treasure chest slowly rotates one full 360 degrees on a turntable, the chest shape and clean outline style NEVER change, fixed camera, flat solid green background, even lighting`;
const video = await generateVideo(orbit, { model: 'grok-imagine-video-1.5-preview', seedImageUrl: `data:${s0.mimeType};base64,${seedBuf.toString('base64')}` });
await writeFile(join(WD, 'orbit.mp4'), Buffer.from(video.bytes));
const frames = await extractFrames(video.bytes, { count: 48 });
for (let i = 0; i < frames.length; i++)
  await writeFile(join(WD, 'images', `frame${String(i + 1).padStart(4, '0')}.png`), frames[i]);
console.log(`orbit $${video.costUsd?.toFixed(3)}, ${frames.length} frames -> ${WD}/images`);
