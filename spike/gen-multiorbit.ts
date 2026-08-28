/**
 * SPIKE — multi-elevation orbits. Reuse existing seed; generate a HIGH (looking down) and
 * a LOW (looking up) orbit with the steerable model, extract frames into work/m_images/
 * alongside the existing mid orbit. Python then masks + reconstructs the combined set.
 * Run: bun spike/gen-multiorbit.ts
 */
import { mkdir, writeFile, readFile, readdir, copyFile } from 'node:fs/promises';
import { join } from 'node:path';
import { generateVideo } from '../tooling/imagegen/providers/xai-video.ts';
import { extractFrames } from '../tooling/imagegen/pipeline/frames.ts';

const WORK = join(import.meta.dir, 'work');
const OUT = join(WORK, 'm_images');
const FRAMES = 48;

// Elevation comes from the (img2img) seed; the stable 1.5 model just holds it through the spin.
const ORBIT_PROMPT = 'the treasure chest slowly rotates one full 360 degrees on a turntable, the chest shape and the camera angle NEVER change, fixed camera, flat solid green background, even lighting';
const SEEDS = { hi: 'seed_hi.png', lo: 'seed_lo.png' } as Record<string, string>;

async function main() {
  await mkdir(OUT, { recursive: true });
  // copy existing mid-elevation frames
  const mid = (await readdir(join(WORK, 'images'))).filter(f => f.endsWith('.png'));
  for (const f of mid) await copyFile(join(WORK, 'images', f), join(OUT, `mid_${f}`));
  console.log(`copied ${mid.length} mid frames`);

  let cost = 0;
  for (const [label, file] of Object.entries(SEEDS)) {
    console.log(`generating ${label} orbit…`);
    const seedUrl = `data:image/png;base64,${(await readFile(join(WORK, file))).toString('base64')}`;
    const v = await generateVideo(ORBIT_PROMPT, { model: 'grok-imagine-video-1.5-preview', seedImageUrl: seedUrl });
    cost += v.costUsd ?? 0;
    await writeFile(join(WORK, `orbit_${label}.mp4`), Buffer.from(v.bytes));
    const frames = await extractFrames(v.bytes, { count: FRAMES });
    for (let i = 0; i < frames.length; i++)
      await writeFile(join(OUT, `${label}_frame${String(i + 1).padStart(4, '0')}.png`), frames[i]);
    console.log(`  ${label}: ${frames.length} frames, $${v.costUsd?.toFixed(3)}`);
  }
  console.log(`DONE. extra video cost $${cost.toFixed(2)}. total frames in m_images: ${(await readdir(OUT)).length}`);
}
main().catch(e => { console.error(e); process.exit(1); });
