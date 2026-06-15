import { join } from 'node:path';
/** Output directory for generated artifacts. Override with GROK_GAME_OUT. */
export function outDir(): string { return process.env.GROK_GAME_OUT || join(process.cwd(), 'out'); }
