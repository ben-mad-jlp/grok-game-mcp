import type { ChiptunePattern } from './chiptune.ts';

/**
 * Render a chiptune pattern to a Standard MIDI File (format 1) — editable in any DAW, tiny,
 * loopable. One track per channel; tempo from bpm. Pure JS, no deps.
 */
const TPQN = 480;
const NOTE_RE = /^([A-Ga-g])([#b]?)(-?\d)$/;
const SEMI: Record<string, number> = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
function midiOf(note: number | string): number {
  if (typeof note === 'number') return Math.round(note);
  const m = NOTE_RE.exec(String(note).trim()); if (!m) return 60;
  const s = SEMI[m[1].toUpperCase()] + (m[2] === '#' ? 1 : m[2] === 'b' ? -1 : 0);
  return s + (parseInt(m[3], 10) + 1) * 12;
}

function varint(n: number): number[] {
  const out = [n & 0x7f]; n >>= 7;
  while (n > 0) { out.unshift((n & 0x7f) | 0x80); n >>= 7; }
  return out;
}
function chunk(id: string, data: number[]): number[] {
  const len = data.length;
  return [...id.split('').map((c) => c.charCodeAt(0)), (len >>> 24) & 255, (len >>> 16) & 255, (len >>> 8) & 255, len & 255, ...data];
}

export function patternToMidi(pat: ChiptunePattern): Buffer {
  const bpm = pat.bpm ?? 120;
  const tracks: number[][] = [];

  // tempo track
  const usPerBeat = Math.round(60000000 / bpm);
  tracks.push(chunk('MTrk', [
    0x00, 0xff, 0x51, 0x03, (usPerBeat >> 16) & 255, (usPerBeat >> 8) & 255, usPerBeat & 255,
    0x00, 0xff, 0x2f, 0x00,
  ]));

  pat.channels.forEach((ch, ci) => {
    const chan = ci % 16;
    type Ev = { tick: number; on: boolean; key: number; vel: number };
    const evs: Ev[] = [];
    for (const n of ch.notes) {
      const key = Math.max(0, Math.min(127, midiOf(n.note)));
      const start = Math.round(n.start * TPQN);
      const dur = Math.max(1, Math.round(n.dur * TPQN));
      const vel = Math.max(1, Math.min(127, Math.round((n.vol ?? 0.8) * 127)));
      evs.push({ tick: start, on: true, key, vel });
      evs.push({ tick: start + dur, on: false, key, vel: 0 });
    }
    evs.sort((a, b) => a.tick - b.tick || (a.on ? 1 : 0) - (b.on ? 1 : 0));
    const data: number[] = [];
    let last = 0;
    for (const e of evs) {
      data.push(...varint(e.tick - last)); last = e.tick;
      data.push((e.on ? 0x90 : 0x80) | chan, e.key, e.vel);
    }
    data.push(0x00, 0xff, 0x2f, 0x00);
    tracks.push(chunk('MTrk', data));
  });

  const header = chunk('MThd', [0x00, 0x01, (tracks.length >> 8) & 255, tracks.length & 255, (TPQN >> 8) & 255, TPQN & 255]);
  return Buffer.from([...header, ...tracks.flat()]);
}
