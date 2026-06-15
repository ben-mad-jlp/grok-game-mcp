import { execFile } from 'node:child_process';
import { mkdtemp, writeFile, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { promisify } from 'node:util';
import { ffmpegPath, hasFfmpeg } from '../imagegen/pipeline/frames.ts';

const execFileAsync = promisify(execFile);

/** Transcode an audio buffer to ogg/mp3/wav via the bundled ffmpeg (game-sized files). */
export async function transcodeAudio(input: Buffer | Uint8Array, codec: 'ogg' | 'mp3' | 'wav'): Promise<Buffer> {
  if (codec === 'wav') return Buffer.from(input);
  if (!(await hasFfmpeg())) throw new Error('ffmpeg not found — required to transcode audio.');
  const dir = await mkdtemp(join(tmpdir(), 'transcode-'));
  try {
    const inPath = join(dir, 'in.wav'); const outPath = join(dir, `out.${codec}`);
    await writeFile(inPath, Buffer.from(input));
    const codecArgs = codec === 'ogg' ? ['-c:a', 'libvorbis', '-q:a', '5'] : ['-c:a', 'libmp3lame', '-q:a', '4'];
    await execFileAsync(ffmpegPath(), ['-nostdin', '-loglevel', 'error', '-y', '-i', inPath, ...codecArgs, outPath]);
    return await readFile(outPath);
  } finally { await rm(dir, { recursive: true, force: true }).catch(() => {}); }
}

export const audioMime = (codec: string) => codec === 'ogg' ? 'audio/ogg' : codec === 'mp3' ? 'audio/mpeg' : 'audio/wav';
