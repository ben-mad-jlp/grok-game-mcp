#!/usr/bin/env bun
/**
 * Local preview gallery for grok-game-mcp output. Serves GROK_GAME_OUT with a gallery that
 * shows images, animates sprite sheets (via their manifest), and plays audio with a shared
 * DSP-preset A/B picker. Run: `bun run src/preview.ts` → http://localhost:8787
 */
import { readdir, readFile, stat } from 'node:fs/promises';
import { join, extname, basename } from 'node:path';
import { outDir, dspPresets, applyAudioDsp } from './core.ts';

const PORT = Number(process.env.GROK_GAME_PREVIEW_PORT || 8787);
const IMG = new Set(['.png', '.jpg', '.jpeg', '.gif', '.webp']);
const AUD = new Set(['.mp3', '.wav', '.ogg']);

async function listAssets() {
  const dir = outDir();
  let files: string[] = [];
  try { files = await readdir(dir); } catch { return { images: [], sheets: [], audio: [] }; }
  const names = new Set(files);
  const images: any[] = [], sheets: any[] = [], audio: any[] = [];
  for (const f of files) {
    const ext = extname(f).toLowerCase();
    if (IMG.has(ext)) {
      const manifestName = f.replace(/\.[^.]+$/, '') + '.json';
      if (names.has(manifestName)) {
        try { sheets.push({ file: f, manifest: JSON.parse(await readFile(join(dir, manifestName), 'utf-8')) }); continue; } catch { /* fall through */ }
      }
      images.push({ file: f });
    } else if (AUD.has(ext)) audio.push({ file: f });
  }
  return { images, sheets, audio };
}

const PAGE = (presets: string[]) => `<!doctype html><html><head><meta charset=utf8><title>grok-game-mcp</title>
<style>body{font:13px system-ui;margin:0;background:#0e0f13;color:#e6e6e6}
header{padding:12px 16px;border-bottom:1px solid #222;font-weight:600}
h3{margin:18px 16px 8px;color:#9aa}
.grid{display:flex;flex-wrap:wrap;gap:12px;padding:0 16px}
.card{background:#171922;border:1px solid #262a36;border-radius:8px;padding:8px;display:flex;flex-direction:column;gap:6px;align-items:center}
.card .nm{font-size:11px;color:#9aa;max-width:200px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
img,canvas{image-rendering:pixelated;background:conic-gradient(#222 90deg,#1a1a1a 0 180deg,#222 0 270deg,#1a1a1a 0) 0/16px 16px;max-width:220px;max-height:220px}
button,select{background:#222634;color:#e6e6e6;border:1px solid #333;border-radius:5px;padding:4px 8px;font-size:11px}
button:hover{background:#2c3142}</style></head><body>
<header>🎮 grok-game-mcp preview <span style=color:#667>· ${'${OUT}'}</span></header>
<div id=app></div>
<script>
const PRESETS=${JSON.stringify(presets)};
async function load(){
 const d=await (await fetch('/api/list')).json();
 const app=document.getElementById('app');app.innerHTML='';
 sec('Sprite sheets',d.sheets,sheetCard);
 sec('Images',d.images,imgCard);
 sec('Audio',d.audio,audCard);
 function sec(t,items,fn){if(!items.length)return;const h=document.createElement('h3');h.textContent=t+' ('+items.length+')';app.append(h);const g=document.createElement('div');g.className='grid';items.forEach(i=>g.append(fn(i)));app.append(g);}
}
function card(name){const c=document.createElement('div');c.className='card';const n=document.createElement('div');n.className='nm';n.textContent=name;c._n=n;return c;}
function imgCard(i){const c=card(i.file);const im=new Image();im.src='/out/'+i.file;c.append(im,c._n);return c;}
function sheetCard(i){const c=card(i.file);const m=i.manifest;const cv=document.createElement('canvas');cv.width=m.frameWidth;cv.height=m.frameHeight;cv.style.width=Math.min(220,m.frameWidth*3)+'px';c.append(cv);
 const im=new Image();im.onload=()=>{let f=0,ang=0;const dir=m.cols&&m.angles>1;const per=dir?m.cols:m.count;const ctx=cv.getContext('2d');ctx.imageSmoothingEnabled=false;
  setInterval(()=>{const fr=m.frames[(dir?ang*m.cols:0)+(f%per)]||m.frames[0];ctx.clearRect(0,0,cv.width,cv.height);ctx.drawImage(im,fr.x,fr.y,fr.w,fr.h,0,0,cv.width,cv.height);f++;},1000/(m.fps||10));
  if(dir){const s=document.createElement('input');s.type='range';s.min=0;s.max=m.angles-1;s.value=0;s.oninput=()=>ang=+s.value;c.append(s);}
 };im.src='/out/'+i.file;c.append(c._n);return c;}
function audCard(i){const c=card(i.file);const a=document.createElement('audio');a.controls=true;a.src='/out/'+i.file;a.style.width='220px';c.append(a);
 const row=document.createElement('div');const sel=document.createElement('select');sel.innerHTML='<option value="">DSP…</option>'+PRESETS.map(p=>'<option>'+p+'</option>').join('');const b=document.createElement('button');b.textContent='Apply';
 b.onclick=async()=>{if(!sel.value)return;b.textContent='…';await fetch('/api/apply-dsp',{method:'POST',headers:{'content-type':'application/json'},body:JSON.stringify({file:i.file,preset:sel.value})});load();};
 row.append(sel,b);c.append(row,c._n);return c;}
load();setInterval(load,5000);
</script></body></html>`;

Bun.serve({
  port: PORT,
  async fetch(req) {
    const u = new URL(req.url);
    if (u.pathname === '/') return new Response(PAGE(dspPresets()).replace('${OUT}', outDir()), { headers: { 'Content-Type': 'text/html' } });
    if (u.pathname === '/api/list') return Response.json(await listAssets());
    if (u.pathname === '/api/apply-dsp' && req.method === 'POST') {
      try { const { file, preset } = await req.json() as any; const r = await applyAudioDsp(join(outDir(), file), preset, { name: basename(file).replace(/\.[^.]+$/, '') + '-' + preset }); return Response.json({ ok: true, r }); }
      catch (e: any) { return Response.json({ error: e.message }, { status: 400 }); }
    }
    if (u.pathname.startsWith('/out/')) {
      const p = join(outDir(), decodeURIComponent(u.pathname.slice('/out/'.length)));
      try { await stat(p); return new Response(await readFile(p)); } catch { return new Response('not found', { status: 404 }); }
    }
    return new Response('not found', { status: 404 });
  },
});
console.error(`grok-game-mcp preview → http://localhost:${PORT}  (out: ${outDir()})`);
