/**
 * Standalone secret access for grok-game-mcp (replaces collab's config-service coupling).
 * Resolves keys (e.g. XAI_API_KEY) from env first, then an optional config.json in cwd or
 * ~/.grok-game-mcp/config.json.
 */
import { existsSync, readFileSync } from 'node:fs';
import { join } from 'node:path';
import { homedir } from 'node:os';

let cache: Record<string, string> | null = null;
function fileSecrets(): Record<string, string> {
  if (cache) return cache;
  const c: Record<string, string> = {};
  for (const p of [join(homedir(), '.grok-game-mcp', 'config.json'), join(process.cwd(), 'config.json')]) {
    try { if (existsSync(p)) Object.assign(c, JSON.parse(readFileSync(p, 'utf-8'))); } catch { /* ignore */ }
  }
  cache = c;
  return c;
}

export function getSecret(key: string): string | undefined {
  return process.env[key] ?? fileSecrets()[key];
}
