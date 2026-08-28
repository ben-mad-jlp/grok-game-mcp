/** SPIKE — img2img elevation seeds: re-shoot the SAME chest from high/low angles. */
import { writeFile, readFile } from 'node:fs/promises';
import { join } from 'node:path';
import { xaiProvider } from '../tooling/imagegen/providers/xai.ts';

const WORK = join(import.meta.dir, 'work');
const ref = `data:image/png;base64,${(await readFile(join(WORK, 'seed.png'))).toString('base64')}`;
const SHOTS: Record<string, string> = {
  hi: 'the EXACT same weathered wooden treasure chest as the reference image, identical wood grain iron bands and brass lock, but photographed from a HIGH overhead angle looking steeply DOWN so the top lid is clearly visible, centered, even lighting, flat solid chroma green background #00b140',
  lo: 'the EXACT same weathered wooden treasure chest as the reference image, identical wood grain iron bands and brass lock, but photographed from a very LOW angle looking UP so the underside front edge is visible, centered, even lighting, flat solid chroma green background #00b140',
};
for (const [label, prompt] of Object.entries(SHOTS)) {
  const r = await xaiProvider.generate(prompt, { resolution: '2k', outDir: '', basename: '', referenceImage: ref });
  const g = r.images[0];
  const buf = g.bytes ? Buffer.from(g.bytes) : Buffer.from(await (await fetch(g.url!)).arrayBuffer());
  await writeFile(join(WORK, `seed_${label}.png`), buf);
  console.log(`${label}: $${r.costUsd?.toFixed(3)}`);
}
