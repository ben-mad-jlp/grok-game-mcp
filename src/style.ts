/**
 * Project style — the cohesion layer. A single {palette, stylePromptFragment, voiceId}
 * applied across every generator so a whole game's assets share one look + sound.
 * Persisted as <out>/style.json.
 */
import { join } from 'node:path';
import { mkdir, readFile, writeFile } from 'node:fs/promises';
import { outDir } from './paths.ts';

export interface ProjectStyle {
  /** Fixed hex palette snapped onto every generated sprite/tile/prop. */
  palette?: string[];
  /** Phrase appended to every image/video generation prompt (aesthetic steer). */
  stylePromptFragment?: string;
  /** Default Grok TTS voice for voiceovers. */
  voiceId?: string;
}

function stylePath(): string { return join(outDir(), 'style.json'); }

export async function loadStyle(): Promise<ProjectStyle> {
  try { return JSON.parse(await readFile(stylePath(), 'utf-8')) as ProjectStyle; }
  catch { return {}; }
}

export async function setStyle(s: ProjectStyle): Promise<ProjectStyle> {
  const cur = await loadStyle();
  const next: ProjectStyle = { ...cur, ...s };
  if (Array.isArray(s.palette) && s.palette.length === 0) delete next.palette;
  await mkdir(outDir(), { recursive: true });
  await writeFile(stylePath(), JSON.stringify(next, null, 2), 'utf-8');
  return next;
}

export function applyStyleToPrompt(prompt: string, style: ProjectStyle): string {
  const f = style.stylePromptFragment;
  if (!f || prompt.toLowerCase().includes(f.toLowerCase())) return prompt;
  return `${prompt.trim()}, ${f}`;
}
