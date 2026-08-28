/**
 * SPIKE — rebuild COLMAP masks from existing frames with a SOLID silhouette.
 * Background = green pixels flood-filled from the image border. Everything else (incl.
 * interior greenish wood) = object. Then keep largest component implicitly via border-fill.
 * Run: bun spike/remask.ts
 */
import { readdir, writeFile } from 'node:fs/promises';
import { join } from 'node:path';
import { Jimp } from 'jimp';

const WORK = join(import.meta.dir, 'work');

/** greenish = green channel clearly dominant over red & blue (chroma key, robust to shade). */
function isGreen(r: number, g: number, b: number): boolean {
  return g > 90 && g - r > 35 && g - b > 35;
}

async function maskOne(file: string): Promise<number> {
  const img = await Jimp.read(join(WORK, 'images', file));
  const { width: w, height: h, data } = img.bitmap;
  const N = w * h;
  const green = new Uint8Array(N);
  for (let i = 0; i < N; i++) {
    const o = i * 4;
    green[i] = isGreen(data[o], data[o + 1], data[o + 2]) ? 1 : 0;
  }
  // BFS flood-fill from every border green pixel -> mark as true background.
  const bg = new Uint8Array(N);
  const stack: number[] = [];
  const push = (x: number, y: number) => {
    if (x < 0 || y < 0 || x >= w || y >= h) return;
    const i = y * w + x;
    if (green[i] && !bg[i]) { bg[i] = 1; stack.push(i); }
  };
  for (let x = 0; x < w; x++) { push(x, 0); push(x, h - 1); }
  for (let y = 0; y < h; y++) { push(0, y); push(w - 1, y); }
  while (stack.length) {
    const i = stack.pop()!;
    const x = i % w, y = (i / w) | 0;
    push(x - 1, y); push(x + 1, y); push(x, y - 1); push(x, y + 1);
  }
  // object = NOT border-connected-green. Write mask (255 object, 0 bg).
  const mask = new Jimp({ width: w, height: h, color: 0x000000ff });
  let kept = 0;
  for (let i = 0; i < N; i++) {
    const v = bg[i] ? 0 : 255;
    if (v) kept++;
    const o = i * 4;
    mask.bitmap.data[o] = v; mask.bitmap.data[o + 1] = v; mask.bitmap.data[o + 2] = v; mask.bitmap.data[o + 3] = 255;
  }
  await writeFile(join(WORK, 'masks', `${file}.png`), await mask.getBuffer('image/png'));
  return kept / N;
}

const files = (await readdir(join(WORK, 'images'))).filter((f) => f.endsWith('.png')).sort();
const cov: number[] = [];
for (const f of files) cov.push(await maskOne(f));
const avg = cov.reduce((a, b) => a + b, 0) / cov.length;
console.log(`remasked ${files.length} frames. coverage avg ${(avg * 100).toFixed(1)}% (min ${(Math.min(...cov) * 100).toFixed(1)}%, max ${(Math.max(...cov) * 100).toFixed(1)}%)`);
